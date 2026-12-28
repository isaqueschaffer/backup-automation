"""Teste de integração e isolamento entre Contas multi-inquilino.

AVISO:
- Roda EXCLUSIVAMENTE em container contra o PostgreSQL do ambiente local (server/docker-compose.local.yml).
- Exige TRILAN_TESTE_ISOLAMENTO=1 e o pacote httpx (instalado no container de teste).
- Cria registros de teste com sufixo UUID aleatório e apaga tudo no bloco `finally`.
- NUNCA executar contra o banco de produção!
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

# Adiciona server/api ao path
API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

# Não sobrescrever DATABASE_URL, SECRET_KEY, FERNET_KEY, ADMIN_PASSWORD (vêm do container)

def _ambiente_habilitado() -> bool:
    return os.environ.get("TRILAN_TESTE_ISOLAMENTO") == "1"


def _verificar_auditoria_imutavel(client, headers_admin, mA_id, mX_id, contaA_id, cA_id, hash_A, raw_key_A):
    """Gatilho de auditoria imutável (services/auditoria_imutavel.py), contra o PostgreSQL de verdade."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from database import SessionLocal, engine
    from models import AgentLog, Machine
    from services.agent_logs import DIAS_RETENCAO_AUDITORIA, podar_logs

    agora = datetime.utcnow()

    def _bloqueado(acao):
        """Executa `acao(db)`; tem de falhar com a mensagem do gatilho. Devolve o erro."""
        with SessionLocal() as db:
            try:
                acao(db)
                db.commit()
            except DBAPIError as e:
                db.rollback()
                assert "imutavel" in str(e).lower() or "bloqueado" in str(e).lower(), f"erro inesperado: {e}"
                return e
        raise AssertionError("o gatilho de auditoria deveria ter bloqueado a operação")

    # Máquina descartável + linhas: auditoria recente, auditoria velha (além da retenção) e log comum do agente
    with SessionLocal() as db:
        db.add(Machine(id=mX_id, conta_id=contaA_id, customer_id=cA_id, name=f"MachineX-{mX_id.hex[:8]}",
                       api_key_hash=hash_A + "x", api_key_prefix=raw_key_A[:9] + "x", active=True))
        db.commit()
        recente = AgentLog(machine_id=mA_id, event_type="alteracao_usuario", message="teste alterou algo",
                           usuario="auditoria-teste@teste.local", created_at=agora)
        velha = AgentLog(machine_id=mA_id, event_type="alteracao_usuario", message="teste alterou algo antigo",
                         usuario="auditoria-teste@teste.local",
                         created_at=agora - timedelta(days=DIAS_RETENCAO_AUDITORIA + 5))
        comum = AgentLog(machine_id=mA_id, event_type="agent_log", message="log comum do agente", usuario=None,
                         created_at=agora)
        de_x = AgentLog(machine_id=mX_id, event_type="alteracao_usuario", message="teste alterou algo em X",
                        usuario="auditoria-teste@teste.local", created_at=agora)
        db.add_all([recente, velha, comum, de_x])
        db.commit()
        recente_id, velha_id, comum_id = recente.id, velha.id, comum.id

    # UPDATE e DELETE de auditoria recente: bloqueados
    _bloqueado(lambda db: db.execute(text("UPDATE agent_logs SET message = 'adulterada' WHERE id = :i"), {"i": recente_id}))
    _bloqueado(lambda db: db.execute(text("UPDATE agent_logs SET usuario = NULL WHERE id = :i"), {"i": recente_id}))
    _bloqueado(lambda db: db.execute(text("DELETE FROM agent_logs WHERE id = :i"), {"i": recente_id}))
    _bloqueado(lambda db: db.query(AgentLog).filter(AgentLog.id == recente_id).delete(synchronize_session=False))
    # auditoria "velha" também não se altera, só se apaga (retenção)
    _bloqueado(lambda db: db.execute(text("UPDATE agent_logs SET message = 'adulterada' WHERE id = :i"), {"i": velha_id}))

    # TRUNCATE: bloqueado (dentro de transação sempre desfeita: se o gatilho falhasse, nada seria perdido)
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            try:
                conn.execute(text("TRUNCATE agent_logs"))
            except DBAPIError as e:
                assert "bloqueado" in str(e).lower(), f"erro inesperado no TRUNCATE: {e}"
            else:
                raise AssertionError("TRUNCATE em agent_logs deveria ter sido bloqueado")
        finally:
            tx.rollback()

    # Log comum (usuario NULL): continua podendo ser alterado e apagado, como a poda precisa
    with SessionLocal() as db:
        db.execute(text("UPDATE agent_logs SET message = 'log editado' WHERE id = :i"), {"i": comum_id})
        db.commit()
        assert db.query(AgentLog).filter(AgentLog.id == comum_id).one().message == "log editado"
        db.execute(text("DELETE FROM agent_logs WHERE id = :i"), {"i": comum_id})
        db.commit()

    # Poda da retenção (caminho real do ping): apaga só a auditoria além da retenção e mantém a recente
    with SessionLocal() as db:
        podar_logs(db, mA_id, datetime.utcnow())
        db.commit()
        restantes = {l.id for l in db.query(AgentLog).filter(AgentLog.machine_id == mA_id)}
        assert velha_id not in restantes, "a poda deveria apagar a auditoria além da retenção"
        assert recente_id in restantes, "a poda não pode apagar a auditoria recente"

    # Exclusão da máquina pela rota: a auditoria dela vai junto (ON DELETE CASCADE) e a rota não quebra
    r = client.delete(f"/api/v1/machines/{mX_id}", headers=headers_admin)
    assert r.status_code == 204, f"excluir máquina com auditoria deveria dar 204: {r.status_code} {r.text}"
    with SessionLocal() as db:
        assert db.query(Machine).filter(Machine.id == mX_id).count() == 0
        assert db.query(AgentLog).filter(AgentLog.machine_id == mX_id).count() == 0


def test_isolamento_contas():
    if not _ambiente_habilitado():
        # skip, não return: com return o teste aparecia como "passou" sem ter verificado nada (API-03)
        import pytest
        pytest.skip("TRILAN_TESTE_ISOLAMENTO=1 não definido: roda só no container com o PostgreSQL local")

    from fastapi.testclient import TestClient
    from main import app
    from database import SessionLocal
    from models import Plano, Conta, Usuario, Customer, Machine, NVR, Backup, AgentLog, Setting, Notificacao
    from services import senhas
    from auth import generate_api_key
    from services.crypto_service import encrypt
    from config import settings

    sufixo = uuid4().hex[:8]
    senha_admin_original = None

    contaA_id = uuid4()
    contaB_id = uuid4()
    contaV_id = uuid4()
    cA_id = uuid4()
    cB_id = uuid4()
    mA_id = uuid4()
    mB_id = uuid4()
    mV_id = uuid4()
    mX_id = uuid4()  # máquina descartável do teste da auditoria imutável
    nvrV_id = uuid4()
    notifA_id = uuid4()
    usr_adminA_id = uuid4()
    usr_leituraA_id = uuid4()
    usr_adminB_id = uuid4()
    usr_adminV_id = uuid4()
    plano_criado_id = None

    raw_key_A, hash_A = generate_api_key()
    raw_key_B, hash_B = generate_api_key()
    raw_key_V, hash_V = generate_api_key()

    # 1. Montagem dos dados
    with SessionLocal() as db:
        plano = db.query(Plano).filter(Plano.ativo == True).first()
        if not plano:
            plano = Plano(id=uuid4(), nome=f"Plano-{sufixo}", duracao_dias=30, ativo=True)
            db.add(plano)
            db.commit()
            db.refresh(plano)
            plano_criado_id = plano.id

        contaA = Conta(
            id=contaA_id,
            nome=f"ContaA-{sufixo}",
            tipo="INTEGRADOR",
            email_contato=f"contato-a-{sufixo}@teste.local",
            plano_id=plano.id,
            expira_em=datetime.utcnow() + timedelta(days=30),
            ativo=True,
            avisos_enviados=[],
        )
        contaB = Conta(
            id=contaB_id,
            nome=f"ContaB-{sufixo}",
            tipo="CLIENTE_FINAL",
            email_contato=f"contato-b-{sufixo}@teste.local",
            plano_id=plano.id,
            expira_em=datetime.utcnow() + timedelta(days=30),
            ativo=True,
            avisos_enviados=[],
        )
        contaV = Conta(
            id=contaV_id,
            nome=f"ContaV-{sufixo}",
            tipo="INTEGRADOR",
            email_contato=f"contato-v-{sufixo}@teste.local",
            plano_id=plano.id,
            expira_em=datetime.utcnow() - timedelta(days=1),
            ativo=True,
            avisos_enviados=[],
        )
        db.add_all([contaA, contaB, contaV])

        email_adminA = f"admina-{sufixo}@teste.local"
        email_leituraA = f"leituraa-{sufixo}@teste.local"
        email_adminB = f"adminb-{sufixo}@teste.local"
        email_adminV = f"adminv-{sufixo}@teste.local"
        senha_hash = senhas.gerar_hash("SenhaTeste123")

        u_adminA = Usuario(
            id=usr_adminA_id,
            conta_id=contaA_id,
            nome="adminA",
            email=email_adminA,
            senha_hash=senha_hash,
            papel="ADMIN",
            ativo=True,
        )
        u_leituraA = Usuario(
            id=usr_leituraA_id,
            conta_id=contaA_id,
            nome="leituraA",
            email=email_leituraA,
            senha_hash=senha_hash,
            papel="LEITURA",
            ativo=True,
        )
        u_adminB = Usuario(
            id=usr_adminB_id,
            conta_id=contaB_id,
            nome="adminB",
            email=email_adminB,
            senha_hash=senha_hash,
            papel="ADMIN",
            ativo=True,
        )
        u_adminV = Usuario(
            id=usr_adminV_id,
            conta_id=contaV_id,
            nome="adminV",
            email=email_adminV,
            senha_hash=senha_hash,
            papel="ADMIN",
            ativo=True,
        )
        db.add_all([u_adminA, u_leituraA, u_adminB, u_adminV])

        cA = Customer(
            id=cA_id,
            conta_id=contaA_id,
            name=f"ClienteA-{sufixo}",
            active=True,
        )
        cB = Customer(
            id=cB_id,
            conta_id=contaB_id,
            name=f"ClienteB-{sufixo}",
            active=True,
        )
        db.add_all([cA, cB])

        mA = Machine(
            id=mA_id,
            conta_id=contaA_id,
            customer_id=cA_id,
            name=f"MachineA-{sufixo}",
            api_key_hash=hash_A,
            api_key_prefix=raw_key_A[:10],
            active=True,
        )
        mB = Machine(
            id=mB_id,
            conta_id=contaB_id,
            customer_id=cB_id,
            name=f"MachineB-{sufixo}",
            api_key_hash=hash_B,
            api_key_prefix=raw_key_B[:10],
            active=True,
        )
        mV = Machine(
            id=mV_id,
            conta_id=contaV_id,
            customer_id=None,
            name=f"MachineV-{sufixo}",
            api_key_hash=hash_V,
            api_key_prefix=raw_key_V[:10],
            active=True,
        )
        db.add_all([mA, mB, mV])

        nvrV = NVR(
            id=nvrV_id,
            machine_id=mV_id,
            name=f"NVR-V-{sufixo}",
            tipo="NVR",
            ip="10.0.0.1",
            username="u",
            password=encrypt("p"),
            active=True,
        )
        db.add(nvrV)

        # Senha super admin legado
        setting_pwd = db.query(Setting).filter(Setting.key == "admin_password_hash").first()
        if setting_pwd and senhas.eh_hash_bcrypt(setting_pwd.value):
            # Já é hash (API-05): não dá para saber a senha; usa uma temporária e devolve o hash original no fim
            senha_admin_original = setting_pwd.value
            super_pw = f"SenhaSuperTeste-{sufixo}"
            setting_pwd.value = senhas.gerar_hash(super_pw)
        else:
            super_pw = setting_pwd.value if (setting_pwd and setting_pwd.value) else settings.ADMIN_PASSWORD

        db.commit()

        # notifA depende de mA já estar gravada (FK machine_id); por isso vai num commit separado
        notifA = Notificacao(
            id=notifA_id,
            conta_id=contaA_id,
            tipo="AGENTE_OFFLINE",
            titulo=f"Agente offline em 'MachineA-{sufixo}'",
            mensagem="Teste de isolamento.",
            machine_id=mA_id,
        )
        db.add(notifA)
        db.commit()

    try:
        client = TestClient(app)

        # Logins
        r_login_A = client.post("/api/v1/auth/login", json={"email": email_adminA, "password": "SenhaTeste123"})
        assert r_login_A.status_code == 200, f"Falha no login adminA: {r_login_A.text}"
        headers_A = {"Authorization": f"Bearer {r_login_A.json()['access_token']}"}

        r_login_leituraA = client.post("/api/v1/auth/login", json={"email": email_leituraA, "password": "SenhaTeste123"})
        assert r_login_leituraA.status_code == 200, f"Falha no login leituraA: {r_login_leituraA.text}"
        headers_leituraA = {"Authorization": f"Bearer {r_login_leituraA.json()['access_token']}"}

        r_login_B = client.post("/api/v1/auth/login", json={"email": email_adminB, "password": "SenhaTeste123"})
        assert r_login_B.status_code == 200, f"Falha no login adminB: {r_login_B.text}"
        headers_B = {"Authorization": f"Bearer {r_login_B.json()['access_token']}"}

        r_login_V = client.post("/api/v1/auth/login", json={"email": email_adminV, "password": "SenhaTeste123"})
        assert r_login_V.status_code == 200, f"Falha no login adminV: {r_login_V.text}"
        headers_V = {"Authorization": f"Bearer {r_login_V.json()['access_token']}"}

        r_login_super = client.post("/api/v1/auth/login", json={"password": super_pw})
        assert r_login_super.status_code == 200, f"Falha no login super admin: {r_login_super.text}"
        headers_super = {"Authorization": f"Bearer {r_login_super.json()['access_token']}"}

        # 1. adminA GET /api/v1/clients -> contém cA e NÃO contém cB
        r = client.get("/api/v1/clients", headers=headers_A)
        assert r.status_code == 200, f"adminA list clients falhou: {r.status_code}"
        ids_A = [c["id"] for c in r.json()]
        assert str(cA_id) in ids_A, "cA deve constar na listagem de adminA"
        assert str(cB_id) not in ids_A, "cB NÃO deve constar na listagem de adminA"

        # 2. adminA cross-account: GET /clients/{cB} -> 404, /machines/{mB} -> 404, /machines/{mB}/equipamentos -> 404, /backups?machine_id={mB} -> 200 items=[]
        r = client.get(f"/api/v1/clients/{cB_id}", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 para cliente de outra conta, obteve {r.status_code}"

        r = client.get(f"/api/v1/machines/{mB_id}", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 para máquina de outra conta, obteve {r.status_code}"

        r = client.get(f"/api/v1/machines/{mB_id}/equipamentos", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 para equipamentos de máquina de outra conta, obteve {r.status_code}"

        # Testar conexão de equipamento de outra conta -> 404
        r = client.post(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/testar-conexao", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 ao testar conexão em máquina de outra conta, obteve {r.status_code}"
        # Armar/desarmar central de alarme em máquina de outra conta: 404 antes de qualquer comando
        r = client.post(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/alarmes/comando", headers=headers_A,
                        json={"central_id": "3", "acao": "DESARMAR"})
        assert r.status_code == 404, f"Esperado 404 para comando de alarme em máquina de outra conta, obteve {r.status_code}"

        r = client.get(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/backup-guardado/link", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no link do backup guardado de outra conta, obteve {r.status_code}"
        r = client.get(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/backup/link", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no link do backup individual de outra conta, obteve {r.status_code}"
        r = client.get(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/pabx-status", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no PABX de máquina de outra conta, obteve {r.status_code}"
        r = client.get(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/relatorio-pdf", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no PDF de equipamento de outra conta, obteve {r.status_code}"
        r = client.get(f"/api/v1/clients/{cB_id}/relatorio-pdf", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no relatório geral de Cliente de outra conta, obteve {r.status_code}"
        r = client.get(f"/api/v1/secoes?cliente_id={cB_id}", headers=headers_A)
        assert r.status_code == 404, f"Seções do Cliente de outra conta deve dar 404, obteve {r.status_code}"
        r = client.get("/api/v1/secoes/clientes", headers=headers_A)
        assert r.status_code == 200 and str(cB_id) not in {c["cliente_id"] for c in r.json()}, "Seções da conta A não podem listar cB"
        r = client.post("/api/v1/secoes", headers=headers_A, json={"cliente_id": str(cB_id), "nome": "invadida", "objetos": []})
        assert r.status_code == 404, f"Criar seção no Cliente de outra conta deve dar 404, obteve {r.status_code}"
        r = client.put(f"/api/v1/machines/{mB_id}/nome", headers=headers_A, json={"name": "invadida"})
        assert r.status_code == 404, f"Esperado 404 ao renomear máquina de outra conta, obteve {r.status_code}"
        r = client.put(f"/api/v1/machines/{mB_id}/equipamentos/{uuid4()}/pabx-avisos", headers=headers_A, json={"sem_aviso": []})
        assert r.status_code == 404, f"Esperado 404 ao mudar avisos de PABX de outra conta, obteve {r.status_code}"

        r = client.get(f"/api/v1/backups?machine_id={mB_id}", headers=headers_A)
        assert r.status_code == 200, f"Esperado 200 para listagem de backups, obteve {r.status_code}"
        assert r.json().get("items") == [], f"Esperado items vazio para backups de outra conta, obteve {r.json().get('items')}"

        # Inventário de hardware: a conta A nunca recebe máquina da conta B
        r = client.get("/api/v1/consultas/hardware", headers=headers_A)
        assert r.status_code == 200, f"adminA inventário de hardware falhou: {r.status_code}"
        ids_hw = [m["machine_id"] for m in r.json()["maquinas"]]
        assert str(mA_id) in ids_hw and str(mB_id) not in ids_hw, "Inventário da conta A não pode trazer máquina da B"
        r = client.get(f"/api/v1/consultas/hardware?machine_id={mB_id}", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 no inventário de máquina de outra conta, obteve {r.status_code}"
        # Pontos de atenção da Visão Geral: só as máquinas da conta A
        r = client.get("/api/v1/visao-geral/pontos-atencao", headers=headers_A)
        assert r.status_code == 200, f"adminA pontos de atenção falhou: {r.status_code}"
        ids_pa = set(r.json()["maquinas"])
        assert str(mA_id) in ids_pa and str(mB_id) not in ids_pa, "Pontos de atenção da conta A não podem trazer a B"
        r = client.get(f"/api/v1/consultas/pabx?machine_id={mB_id}&atualizar=false", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 na consulta de PABX de outra conta, obteve {r.status_code}"

        # 3. adminA POST /api/v1/clients/{cA}/machines/{mB} -> 404
        r = client.post(f"/api/v1/clients/{cA_id}/machines/{mB_id}", headers=headers_A)
        assert r.status_code == 404, f"Esperado 404 ao vincular máquina de outra conta, obteve {r.status_code}"

        # GLPI é só da equipe da plataforma: conta de integrador não vê chamados nem do próprio Cliente
        r = client.get(f"/api/v1/clients/{cA_id}/chamados", headers=headers_A)
        assert r.status_code == 403, f"Esperado 403 nos chamados do GLPI para conta comum, obteve {r.status_code}"
        r = client.put(f"/api/v1/clients/{cB_id}/glpi-entidade", headers=headers_A, json={"entidade_id": 1})
        assert r.status_code == 403, f"Esperado 403 ao vincular entidade do GLPI por conta comum, obteve {r.status_code}"
        r = client.post(f"/api/v1/clients/{cA_id}/chamados", headers=headers_A, json={"titulo": "Teste", "descricao": "x"})
        assert r.status_code == 403, f"Esperado 403 ao abrir chamado no GLPI por conta comum, obteve {r.status_code}"

        # 4. leituraA GET /api/v1/clients -> 200; POST /api/v1/clients -> 403
        r = client.get("/api/v1/clients", headers=headers_leituraA)
        assert r.status_code == 200, f"leituraA GET /clients falhou: {r.status_code}"
        r = client.post("/api/v1/clients", headers=headers_leituraA, json={"name": f"NovoCli-{sufixo}"})
        assert r.status_code == 403, f"Esperado 403 para leituraA criar cliente, obteve {r.status_code}"

        # 5. adminV POST /api/v1/clients -> 403 com "vencida" no detail; GET /auth/me -> status VENCIDA e somente_leitura is True
        r = client.post("/api/v1/clients", headers=headers_V, json={"name": f"CliVencido-{sufixo}"})
        assert r.status_code == 403, f"Esperado 403 para adminV criar cliente, obteve {r.status_code}"
        assert "vencida" in r.json().get("detail", "").lower(), f"Esperado 'vencida' no detail de erro, obteve {r.json()}"

        r = client.get("/api/v1/auth/me", headers=headers_V)
        assert r.status_code == 200, f"adminV GET /auth/me falhou: {r.status_code}"
        me_v = r.json()
        assert me_v.get("conta", {}).get("status") == "VENCIDA", f"Esperado status VENCIDA, obteve {me_v.get('conta')}"
        assert me_v.get("somente_leitura") is True, f"Esperado somente_leitura=True para conta vencida, obteve {me_v.get('somente_leitura')}"

        # 6. adminB GET /api/v1/auth/me -> rotulos.grupo_plural == "Setores"
        r = client.get("/api/v1/auth/me", headers=headers_B)
        assert r.status_code == 200, f"adminB GET /auth/me falhou: {r.status_code}"
        rotulos_b = r.json().get("rotulos", {})
        assert rotulos_b.get("grupo_plural") == "Setores", f"Esperado grupo_plural 'Setores', obteve {rotulos_b.get('grupo_plural')}"

        # 7. Super admin sem X-Conta-ID fica na conta da plataforma (não vê cA nem cB); com X-Conta-ID vê só a conta escolhida
        r = client.get("/api/v1/clients", headers=headers_super)
        assert r.status_code == 200, f"super admin GET /clients falhou: {r.status_code}"
        ids_super = [c["id"] for c in r.json()]
        assert str(cA_id) not in ids_super and str(cB_id) not in ids_super, "Super admin sem conta escolhida fica na conta da plataforma e NÃO deve ver cA nem cB"

        r = client.get("/api/v1/auth/me", headers=headers_super)
        assert r.status_code == 200, f"super admin GET /auth/me falhou: {r.status_code}"
        assert (r.json().get("conta") or {}).get("plataforma") is True, "Super admin sem conta escolhida deve estar na conta da plataforma"

        headers_super_A = {**headers_super, "X-Conta-ID": str(contaA_id)}
        r = client.get("/api/v1/clients", headers=headers_super_A)
        assert r.status_code == 200, f"super admin filtrado GET /clients falhou: {r.status_code}"
        ids_super_A = [c["id"] for c in r.json()]
        assert str(cA_id) in ids_super_A, "Super admin filtrado para A deve ver cA"
        assert str(cB_id) not in ids_super_A, "Super admin filtrado para A NÃO deve ver cB"

        headers_super_B = {**headers_super, "X-Conta-ID": str(contaB_id)}
        r = client.get("/api/v1/clients", headers=headers_super_B)
        assert r.status_code == 200, f"super admin filtrado para B GET /clients falhou: {r.status_code}"
        ids_super_B = [c["id"] for c in r.json()]
        assert str(cB_id) in ids_super_B and str(cA_id) not in ids_super_B, "Super admin filtrado para B deve ver só cB"

        # 8. adminA GET /api/v1/admin/contas -> 403
        r = client.get("/api/v1/admin/contas", headers=headers_A)
        assert r.status_code == 403, f"Esperado 403 para adminA em /admin/contas, obteve {r.status_code}"

        # 8b. Operações por conta: o super admin bloqueia "Máquinas" na conta A; adminA não renomeia (403) nem altera
        # as próprias operações; o super admin, dentro da conta A, continua podendo; desbloqueado, adminA volta a poder
        r = client.put(f"/api/v1/admin/contas/{contaA_id}", headers=headers_super, json={"operacoes_bloqueadas": ["maquinas"]})
        assert r.status_code == 200 and r.json().get("operacoes_bloqueadas") == ["maquinas"], f"bloquear operação: {r.status_code} {r.text}"
        r = client.put(f"/api/v1/admin/contas/{contaA_id}", headers=headers_A, json={"operacoes_bloqueadas": []})
        assert r.status_code == 403, f"adminA não pode mudar as próprias operações, obteve {r.status_code}"
        r = client.get("/api/v1/auth/me", headers=headers_A)
        assert r.json().get("operacoes_bloqueadas") == ["maquinas"], f"/auth/me deve trazer o bloqueio: {r.json()}"
        r = client.put(f"/api/v1/machines/{mA_id}/nome", headers=headers_A, json={"name": "Renomeada"})
        assert r.status_code == 403, f"Esperado 403 ao renomear com Máquinas bloqueado, obteve {r.status_code}"
        r = client.put(f"/api/v1/machines/{mA_id}/nome", headers=headers_super_A, json={"name": "Renomeada pelo super"})
        assert r.status_code == 200, f"Super admin dentro da conta deve poder tudo, obteve {r.status_code} {r.text}"
        r = client.get("/api/v1/clients", headers=headers_A)
        assert r.status_code == 200, "Bloquear Máquinas não pode impedir de ver"
        r = client.put(f"/api/v1/admin/contas/{contaA_id}", headers=headers_super, json={"operacoes_bloqueadas": []})
        assert r.status_code == 200 and r.json().get("operacoes_bloqueadas") == [], f"desbloquear: {r.status_code}"
        r = client.put(f"/api/v1/machines/{mA_id}/nome", headers=headers_A, json={"name": "Renomeada"})
        assert r.status_code == 200, f"Desbloqueado, adminA volta a renomear, obteve {r.status_code} {r.text}"

        # 9. Agente de mV (X-Client-ID / X-API-Key): GET /agent/config -> equipamentos=[]; POST /agent/backup/report -> 403
        headers_agent = {"X-Client-ID": str(mV_id), "X-API-Key": raw_key_V}
        r = client.get("/api/v1/agent/config", headers=headers_agent)
        assert r.status_code == 200, f"Agente mV GET /agent/config falhou: {r.status_code}"
        assert r.json().get("equipamentos") == [], f"Esperado equipamentos=[] para máquina de conta vencida, obteve {r.json().get('equipamentos')}"

        agora_iso = datetime.utcnow().isoformat()
        report_minimo = {
            "started_at": agora_iso,
            "finished_at": agora_iso,
            "status": "OK",
            "nvr_results": [],
        }
        r = client.post("/api/v1/agent/backup/report", headers=headers_agent, json=report_minimo)
        assert r.status_code == 403, f"Esperado 403 para /agent/backup/report de conta vencida, obteve {r.status_code}"

        # 10. Notificações: adminA vê a sua, adminB não vê; super admin sem conta escolhida também não (mesma regra
        # do item 7: fica na conta da plataforma); filtrado para A (X-Conta-ID) vê; PUT config exige admin
        r = client.get("/api/v1/notificacoes", headers=headers_A)
        assert r.status_code == 200, f"adminA GET /notificacoes falhou: {r.status_code}"
        ids_notif_A = [n["id"] for n in r.json()]
        assert str(notifA_id) in ids_notif_A, "notifA deve constar na listagem de adminA"

        r = client.get("/api/v1/notificacoes", headers=headers_B)
        assert r.status_code == 200, f"adminB GET /notificacoes falhou: {r.status_code}"
        assert str(notifA_id) not in [n["id"] for n in r.json()], "notifA NÃO deve constar na listagem de adminB"

        r = client.get("/api/v1/notificacoes", headers=headers_super)
        assert r.status_code == 200, f"super admin GET /notificacoes falhou: {r.status_code}"
        assert str(notifA_id) not in [n["id"] for n in r.json()], "Super admin sem conta escolhida (conta da plataforma) NÃO deve ver notifA"

        r = client.get("/api/v1/notificacoes", headers=headers_super_A)
        assert r.status_code == 200, f"super admin filtrado para A GET /notificacoes falhou: {r.status_code}"
        assert str(notifA_id) in [n["id"] for n in r.json()], "Super admin filtrado para A deve ver notifA"

        r = client.put("/api/v1/notificacoes/config/BACKUP_FALHOU", headers=headers_leituraA, json={"ativo": False})
        assert r.status_code == 403, f"Esperado 403 para leituraA alterar config de notificação, obteve {r.status_code}"

        r = client.put("/api/v1/notificacoes/config/BACKUP_FALHOU", headers=headers_A, json={"ativo": False})
        assert r.status_code == 200, f"adminA PUT config de notificação falhou: {r.status_code}"
        assert r.json().get("ativo") is False, f"Esperado ativo=False, obteve {r.json()}"

        # 10b. Auditoria imutável (item 7.11): o gatilho de agent_logs só existe no PostgreSQL, por isso o teste mora aqui
        _verificar_auditoria_imutavel(client, headers_A, mA_id, mX_id, contaA_id, cA_id, hash_A, raw_key_A)

        # 11. adminA POST /api/v1/auth/trocar-senha -> 200; token ANTIGO em GET /auth/me -> 401
        r = client.post(
            "/api/v1/auth/trocar-senha",
            headers=headers_A,
            json={"senha_atual": "SenhaTeste123", "senha_nova": "OutraSenha456"},
        )
        assert r.status_code == 200, f"Falha na troca de senha de adminA: {r.status_code} {r.text}"

        r = client.get("/api/v1/auth/me", headers=headers_A)
        assert r.status_code == 401, f"Esperado 401 para token antigo após troca de senha, obteve {r.status_code}"

        print("\nTODAS AS 11 ASSERÇÕES DE ISOLAMENTO DE CONTAS PASSARAM COM SUCESSO! [OK]")

    finally:
        with SessionLocal() as db_clean:
            try:
                if senha_admin_original is not None:
                    db_clean.query(Setting).filter(Setting.key == "admin_password_hash").update(
                        {"value": senha_admin_original}, synchronize_session=False)
                from models import ConfiguracaoNotificacao
                db_clean.query(Notificacao).filter(Notificacao.conta_id.in_([contaA_id, contaB_id, contaV_id])).delete(synchronize_session=False)
                db_clean.query(ConfiguracaoNotificacao).filter(ConfiguracaoNotificacao.conta_id.in_([contaA_id, contaB_id, contaV_id])).delete(synchronize_session=False)
                db_clean.query(NVR).filter(NVR.machine_id.in_([mA_id, mB_id, mV_id])).delete(synchronize_session=False)
                db_clean.query(Backup).filter(Backup.machine_id.in_([mA_id, mB_id, mV_id])).delete(synchronize_session=False)
                # Sem apagar AgentLog à mão: as linhas de auditoria (usuario preenchido) só saem pela exclusão da
                # Máquina (ON DELETE CASCADE), único caminho que o gatilho aceita
                db_clean.query(Machine).filter(Machine.id.in_([mA_id, mB_id, mV_id, mX_id])).delete(synchronize_session=False)
                db_clean.query(Customer).filter(Customer.id.in_([cA_id, cB_id])).delete(synchronize_session=False)
                db_clean.query(Usuario).filter(Usuario.id.in_([usr_adminA_id, usr_leituraA_id, usr_adminB_id, usr_adminV_id])).delete(synchronize_session=False)
                db_clean.query(Conta).filter(Conta.id.in_([contaA_id, contaB_id, contaV_id])).delete(synchronize_session=False)
                if plano_criado_id is not None:
                    db_clean.query(Plano).filter(Plano.id == plano_criado_id).delete(synchronize_session=False)
                db_clean.commit()
            except Exception as e:
                db_clean.rollback()
                print(f"Erro na limpeza dos testes de isolamento: {e}")


if __name__ == "__main__":
    if not _ambiente_habilitado():
        print("Pulado: defina TRILAN_TESTE_ISOLAMENTO=1 (só no banco local)")
        sys.exit(0)
    test_isolamento_contas()
