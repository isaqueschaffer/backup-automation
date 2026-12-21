"""Padrões de acesso da UNM2000 (21/12/2026): Telnet GEPON e login da API (usuário Admin + senha das Configurações)
nos campos vazios da config que vai para o agente. Roda com SQLite em memória."""
from types import SimpleNamespace

from database import Base, SessionLocal, engine
from models import Setting
from services import padroes_unm2000 as p
from services.crypto_service import decrypt


def _db():
    Base.metadata.create_all(bind=engine, tables=[Base.metadata.tables["settings"]])
    db = SessionLocal()
    db.query(Setting).delete()
    db.commit()
    return db


def test_telnet_gepon_quando_vazio():
    cfg = p.com_padroes("OLT", {"fabricante_olt": "UNM2000", "olts": "192.168.1.2"})
    assert (cfg["telnet_usuario"], cfg["telnet_senha"], cfg["telnet_enable"]) == ("GEPON", "GEPON", "GEPON")


def test_valores_proprios_prevalecem():
    cfg = p.com_padroes("OLT", {"fabricante_olt": "UNM2000", "telnet_usuario": "op", "telnet_senha": "s1",
                                "telnet_enable": "e1"})
    assert (cfg["telnet_usuario"], cfg["telnet_senha"], cfg["telnet_enable"]) == ("op", "s1", "e1")
    # Senha própria sem enable: o enable continua vazio (o agente usa a senha do Telnet, como antes)
    cfg = p.com_padroes("OLT", {"fabricante_olt": "UNM2000", "telnet_senha": "s1"})
    assert cfg["telnet_usuario"] == "GEPON" and not cfg.get("telnet_enable")


def test_outros_fabricantes_e_tipos_nao_mudam():
    huawei = {"fabricante_olt": "HUAWEI"}
    assert p.com_padroes("OLT", huawei) == huawei
    assert p.com_padroes("NVR", {}) == {}
    assert p.com_padroes("OLT", None) is None


def test_api_usuario_padrao_e_senha_das_configuracoes():
    db = _db()
    try:
        cfg = p.com_padroes("OLT", {"fabricante_olt": "UNM2000"}, db)
        assert cfg["api_usuario"] == "Admin" and "api_senha" not in cfg  # sem senha gravada, nada de senha
        p.gravar_api_padrao(db, None, "senha-teste")
        db.commit()
        guardada = db.query(Setting).filter(Setting.key == p.CHAVE_API_SENHA).one().value
        assert guardada != "senha-teste" and decrypt(guardada) == "senha-teste"  # cifrada no banco
        cfg = p.com_padroes("OLT", {"fabricante_olt": "UNM2000"}, db)
        assert (cfg["api_usuario"], cfg["api_senha"]) == ("Admin", "senha-teste")
        proprio = p.com_padroes("OLT", {"fabricante_olt": "UNM2000", "api_usuario": "u", "api_senha": "s"}, db)
        assert (proprio["api_usuario"], proprio["api_senha"]) == ("u", "s")
        p.gravar_api_padrao(db, "", "")  # em branco mantém
        db.commit()
        assert p.api_padrao(db) == ("Admin", "senha-teste")
    finally:
        db.close()


def test_tarefa_de_onu_usa_gepon_quando_o_equipamento_nao_tem_telnet():
    from services.provisionamento_onu import _olt_do_pedido
    eq = SimpleNamespace(tipo="OLT", config_extra={"fabricante_olt": "UNM2000", "olts": "192.168.96.2"}, ip="127.0.0.1")
    cfg, host = _olt_do_pedido(eq, None)
    assert cfg["telnet_usuario"] == "GEPON" and host["ip"] == "192.168.96.2"
