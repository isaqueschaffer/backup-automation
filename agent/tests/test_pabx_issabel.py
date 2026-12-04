"""PABX Issabel: leitura do estado pela web (saídas do Asterisk e quadros do painel), coleta periódica, backup com
motivo de falha e exclusão apenas do arquivo criado pelo próprio backup. Exemplos fictícios no formato do Issabel."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import status_pabx                 # noqa: E402
from src.pabx import issabel, issabel_status            # noqa: E402

PEERS = """Name/username             Host                                    Dyn Forcerport Comedia    ACL Port     Status      Description
100/100                   10.0.0.17                                D  Yes        Yes         A  5060     OK (16 ms)
101/101                   10.0.0.65                                D  Yes        Yes         A  50239    LAGGED (2100 ms)
102/102                   (Unspecified)                            D  Yes        Yes         A  0        UNKNOWN
103/103                   (Unspecified)                            D  Yes        Yes         A  0        OK (7 ms)
900/900                   10.0.0.15                                D  No         No          A  5062     OK (11 ms)
OPERADORA                 10.0.0.47                                   Yes        Yes            5060     UNREACHABLE
semqualify                10.0.0.48                                                            5060     Unmonitored
7 sip peers [Monitored: 4 online, 2 offline Unmonitored: 1 online, 0 offline]
"""
FILAS = """default has 0 calls (max unlimited) in 'ringall' strategy (0s holdtime, 0s talktime), W:0, C:0, A:0, SL:0.0% within 0s
   No Members
   No Callers

9 has 2 calls (max unlimited) in 'linear' strategy (14s holdtime, 45s talktime), W:0, C:416, A:64, SL:97.4% within 60s
   Members:
      RECEPCAO (Local/100@from-queue/n from hint:100@ext-local) (ringinuse enabled) (Not in use) has taken 28 calls (last was 167 secs ago)
      Local/11999998888#@from-queue/n (ringinuse enabled) (Unavailable) has taken no calls yet
      FINANCEIRO (Local/101@from-queue/n from hint:101@ext-local) (ringinuse enabled) (paused was 5 secs ago) (In use) has taken 1 calls (last was 9 secs ago)
   Callers:
      1. SIP/900-00000001 (wait: 0:05, prio: 0)

"""
REGISTROS = """Host                                    dnsmgr Username       Refresh State                Reg.Time
sip.operadora.exemplo:5060              N      1730000000         105 Registered           Fri, 04 Dec 2026 13:00:00
10.0.0.99:5060                          N      usuario            120 Request Sent
2 SIP registrations.
"""
GLOBAIS = """   OUTDISABLE_2=off
   OUT_2=SIP/OPERADORA
   OUTDISABLE_1=on
   OUT_1=AMP:SIP/900/$OUTNUM$
"""
AMPUSER = """/AMPUSER/100/cidname                              : RECEPCAO
/AMPUSER/101/cidname                              : FINANCEIRO
/AMPUSER/102/cidname                              : SALA
/AMPUSER/103/cidname                              : INTERFONE
/AMPUSER/900/cidname                              : 900
/AMPUSER/100/voicemail                            : novm
"""
RECURSOS = """<input type="hidden" name="memgauge_value" id="memgauge_value" value="0.1439" />
<input type="hidden" name="swapgauge_value" id="swapgauge_value" value="0.0009" />
<div class=neo-applet-tline><div class='neo-applet-titem'><strong>Processador:</strong></div>
<div class='neo-applet-tdesc'>Intel(R) Core(TM) i7 CPU @ 1.90GHz</div></div>
<div class='neo-applet-tdesc'>189 dia(s) 7 minuto(s)</div>"""
DISCO = """<script> var ram = new JustGage({ id: "dashboard-applet-hd-usage", value: 91.534, min: 0, max: 100 });</script>
<div><strong>Tamanho:</strong> 226.62GB</div><div><strong>Montagem:</strong> /</div>"""
HORA = """<input type="text" name="date" id="datepicker" value="04 Dec 2026" style="width:10em" READONLY>
<select name="ServerDate_Hour"><option value="00">00</option><option value="13" selected="selected">13</option></select>
<select name="ServerDate_Minute"><option value="24" selected="selected">24</option></select>
<select name="ServerDate_Second"><option value="29" selected="selected">29</option></select>
<select name="TimeZone"><option value="America/Sao_Paulo" selected="selected">America/Sao_Paulo</option></select>"""
TELA_LOGIN = '<form><input type="text" name="input_user"><input type="password" name="input_pass"></form>'


class Resp:
    def __init__(self, texto="", status=200, dados=b"", cabecalhos=None):
        self.text, self.status_code, self.dados = texto, status, dados
        self.headers = cabecalhos or {}

    def iter_content(self, chunk_size=1):
        yield self.dados

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def close(self):
        pass


class IssabelFalso(requests.Session):
    """Sessão que imita o menu backup_restore: gera, lista, entrega e apaga arquivos."""

    def __init__(self, senha="certa", falha_ao_gerar=False, guardados=("issabelbackup-20260101000000-zz.tar",)):
        super().__init__()
        self.senha, self.falha_ao_gerar = senha, falha_ao_gerar
        self.arquivos = list(guardados)
        self.apagados, self.logado = [], False
        self.conteudo = b"conteudo-do-tar" * 10

    def post(self, url, data=None, **kw):
        if "submit_login" in data:
            self.logado = data["input_pass"] == self.senha
            if self.logado:
                self.cookies.set(issabel.COOKIE_SESSAO, "abc123xyz9")   # sufixo da sessão: "a9"
            return Resp("<html>painel</html>" if self.logado else TELA_LOGIN)
        if data.get("process"):
            nome = "issabelbackup-20260204101112-a9.tar"
            if self.falha_ao_gerar:
                return Resp(f"Não foi possível gerar o arquivo de backup: {nome}")
            self.arquivos.insert(0, nome)
            return Resp(f"Backup Efetuado!: {nome}")
        if "delete_backup" in data:
            for chave in data:
                if chave.startswith("chk["):
                    self.apagados.append(chave[4:-1])
                    self.arquivos.remove(chave[4:-1])
            return Resp("ok")
        raise AssertionError(data)

    def get(self, url, **kw):
        if not self.logado:
            return Resp(TELA_LOGIN)
        if "download_file" in url:
            return Resp(dados=self.conteudo, cabecalhos={"Content-Length": str(len(self.conteudo))})
        return Resp("".join(f"<input type='checkbox' name='chk[{n}]'/><a href='?file_name={n}'>{n}</a>" for n in self.arquivos))


EQ = {"name": "PABX", "tipo": "PABX", "ip": "10.0.0.2", "username": "admin", "password": "certa"}


class Leitores(unittest.TestCase):
    def test_peers(self):
        peers = {p["nome"]: p for p in issabel_status.ler_peers_sip(PEERS)}
        self.assertEqual(len(peers), 7)
        self.assertEqual((peers["100"]["status"], peers["100"]["latencia_ms"], peers["100"]["ip"]), ("ONLINE", 16, "10.0.0.17"))
        self.assertTrue(peers["101"]["lento"])
        self.assertEqual(peers["102"]["status"], "OFFLINE")
        self.assertEqual(peers["103"]["status"], "ONLINE")
        self.assertEqual(peers["OPERADORA"]["status"], "OFFLINE")
        self.assertEqual(peers["semqualify"]["status"], "SEM_MONITORAMENTO")

    def test_ramais_e_troncos(self):
        ramais, troncos = issabel_status.montar_ramais_e_troncos(
            issabel_status.ler_peers_sip(PEERS), issabel_status.ler_nomes_dos_ramais(AMPUSER),
            issabel_status.ler_troncos_das_rotas(GLOBAIS))
        self.assertEqual([r["numero"] for r in ramais], ["100", "101", "102", "103", "900"])
        t = {x["peer"]: x for x in troncos}
        self.assertEqual(set(t), {"900", "OPERADORA", "semqualify"})
        self.assertTrue(t["900"]["ramal"] and t["900"]["desativado"])
        self.assertFalse(t["OPERADORA"]["desativado"])

    def test_filas_sem_telefone_completo(self):
        filas = issabel_status.ler_filas(FILAS)
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual((f["numero"], f["esperando"], f["atendidas"], f["abandonadas"], f["nivel_servico"]), ("9", 2, 416, 64, 97.4))
        self.assertEqual([m["nome"] for m in f["membros"]], ["RECEPCAO", "Número externo", "FINANCEIRO"])
        self.assertTrue(f["membros"][2]["pausado"])
        self.assertNotIn("11999998888", str(filas))

    def test_registros_sem_usuario(self):
        r = issabel_status.ler_registros_sip(REGISTROS)
        self.assertEqual([(x["estado"], x["ok"]) for x in r], [("Registered", True), ("Request Sent", False)])
        self.assertNotIn("1730000000", str(r))

    def test_pjsip(self):
        texto = ("  Endpoint:  200/200                                              Not in use    0 of inf\n"
                 "        Contact:  200/sip:200@10.0.0.9:5060          abc Avail        12.1\n"
                 "  Endpoint:  201                                                  Unavailable   0 of inf\n"
                 "  Endpoint:  <Endpoint/CID.....................................>  <State.....>  <Channels.>\n")
        e = issabel_status.ler_endpoints_pjsip(texto)
        self.assertEqual([(x["nome"], x["status"], x["ip"]) for x in e],
                         [("200", "ONLINE", "10.0.0.9"), ("201", "OFFLINE", None)])

    def test_saude(self):
        self.assertEqual(issabel_status.ler_quadro_recursos(RECURSOS),
                         {"memoria_pct": 14.4, "swap_pct": 0.1, "servidor_ligado_s": 189 * 86400 + 420})
        self.assertEqual(issabel_status.ler_quadro_disco(DISCO), {"disco_pct": 91.5, "disco_tamanho": "226.62GB"})
        self.assertEqual(issabel_status.ler_relogio(HORA),
                         {"relogio_hora": "2026-12-04T13:24:29", "relogio_fuso": "America/Sao_Paulo"})
        self.assertEqual(issabel_status.duracao_s("11 weeks, 4 days, 3 hours, 17 minutes, 20 seconds"),
                         11 * 604800 + 4 * 86400 + 3 * 3600 + 17 * 60 + 20)
        self.assertEqual(issabel_status.limpar_aparelho("Fanvil X1S 2.4.12 0c:38:3e:2f:e2:61"), "Fanvil X1S 2.4.12")
        self.assertEqual(issabel_status.limpar_aparelho("Intelbras UAC/3.0 VTO SN:WF0L500"), "Intelbras UAC/3.0 VTO")
        # Asterisk 11 com o Useragent vazio: não pode pegar a linha de baixo
        self.assertIsNone(issabel_status.ler_aparelho(
            "  Useragent    : \n  Reg. Contact : sip:1001@192.168.12.65:5060\n  Qualify Freq : 60000 ms"))
        self.assertEqual(issabel_status.ler_aparelho("  Useragent    : Yealink SIP-T21P 52.84.0.15\n"),
                         "Yealink SIP-T21P 52.84.0.15")


class Backup(unittest.TestCase):
    def _backup(self, falso):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.object(issabel, "_nova_sessao", return_value=falso):
            res = issabel.realizar_backup_issabel(EQ, Path(pasta))
            return res, sorted(p.name for p in Path(pasta).iterdir())

    def test_ok_apaga_so_o_arquivo_criado(self):
        falso = IssabelFalso()
        res, arquivos = self._backup(falso)
        self.assertEqual(res["status"], "OK")
        self.assertEqual(arquivos, ["issabelbackup-20260204101112-a9.tar"])
        self.assertEqual(falso.apagados, ["issabelbackup-20260204101112-a9.tar"])
        self.assertEqual(falso.arquivos, ["issabelbackup-20260101000000-zz.tar"])

    def test_senha_errada(self):
        falso = IssabelFalso(senha="outra")
        res, arquivos = self._backup(falso)
        self.assertEqual((res["status"], res["motivo"]), ("ERRO", "o Issabel recusou o usuário ou a senha"))
        self.assertEqual((arquivos, falso.apagados), ([], []))

    def test_falha_ao_gerar_nao_baixa_nem_apaga(self):
        falso = IssabelFalso(falha_ao_gerar=True)
        res, arquivos = self._backup(falso)
        self.assertEqual(res["status"], "ERRO")
        self.assertIn("não conseguiu gerar", res["motivo"])
        self.assertEqual((arquivos, falso.apagados), ([], []))

    def test_download_incompleto_nao_apaga_nem_deixa_arquivo(self):
        falso = IssabelFalso()
        original = falso.get

        def get(url, **kw):
            if "download_file" in url:
                return Resp(dados=b"meio", cabecalhos={"Content-Length": "999"})
            return original(url, **kw)

        falso.get = get
        res, arquivos = self._backup(falso)
        self.assertEqual(res["status"], "ERRO")
        self.assertIn("incompleto", res["motivo"])
        self.assertEqual((arquivos, falso.apagados), ([], []))

    def test_nunca_apaga_arquivo_de_outra_sessao_ou_ja_existente(self):
        s = requests.Session()
        s.cookies.set(issabel.COOKIE_SESSAO, "abc123xyz9")
        meu = "issabelbackup-20260204101112-a9.tar"
        self.assertTrue(issabel.arquivo_criado_agora(s, meu, []))
        self.assertTrue(issabel.arquivo_criado_agora(s, meu, None))
        self.assertFalse(issabel.arquivo_criado_agora(s, meu, [meu]))
        self.assertFalse(issabel.arquivo_criado_agora(s, "issabelbackup-20260204101112-zz.tar", []))
        self.assertFalse(issabel.arquivo_criado_agora(s, "../x.tar", []))
        self.assertFalse(issabel.arquivo_criado_agora(requests.Session(), meu, []))

    def test_tunel_apaga_so_depois_do_envio(self):
        from src.backup import tunel
        falso = IssabelFalso()
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso):
            res = issabel.preparar_backup_issabel_tunel(EQ, limite_memoria=10_000)
        self.assertEqual(res["status"], "PRONTO")
        self.assertEqual(falso.apagados, [])
        tunel._depois_do_envio([res], {"PABX": res.pop("_apos_envio")})
        self.assertEqual(falso.apagados, ["issabelbackup-20260204101112-a9.tar"])


class Coleta(unittest.TestCase):
    def setUp(self):
        for guardado in (status_pabx._sessoes, status_pabx._recusadas, status_pabx._aparelhos, status_pabx._backups,
                         status_pabx._saudes, status_pabx._lida_em, status_pabx._ultimo):
            guardado.clear()

    def _falso(self):
        falso = IssabelFalso()
        saidas = {"core show version": "Asterisk 13.22.0 built by x", "core show uptime": "System uptime: 1 day",
                  "core show channels count": "0 active channels\n0 active calls", "database show AMPUSER": AMPUSER,
                  "sip show peers": PEERS, "pjsip show endpoints": "No objects found.", "dialplan show globals": GLOBAIS,
                  "sip show registry": REGISTROS, "queue show": FILAS}
        base_post, base_get = falso.post, falso.get
        falso.comandos = []

        def post(url, data=None, **kw):
            if "txtCommand" in data:
                cmd = data["txtCommand"]
                falso.comandos.append(cmd)
                saida = saidas.get(cmd, "  Useragent    : Fanvil X1S 2.4.12 0c:38:3e:2f:e2:61")
                return Resp(f"<pre>{saida.replace('<', '&lt;')}</pre>")
            return base_post(url, data=data, **kw)

        def get(url, **kw):
            if not falso.logado:
                return Resp(TELA_LOGIN)
            if "SystemResources" in url or "HardDrives" in url:
                import json
                return Resp(json.dumps({"html": RECURSOS if "SystemResources" in url else DISCO}))
            if "time_config" in url:
                return Resp(HORA)
            return base_get(url, **kw)

        falso.post, falso.get = post, get
        return falso

    def test_coleta_completa_e_reaproveita_a_sessao(self):
        falso = self._falso()
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso) as nova:
            lista = status_pabx.coletar_status_pabx([EQ, {**EQ, "name": "desligado", "config_extra": {"monitorar": False}}])
            status_pabx.coletar_status_pabx([EQ])
        self.assertEqual(nova.call_count, 1)
        self.assertEqual(len(lista), 1)
        d = lista[0]
        self.assertIsNone(d["erro"])
        self.assertEqual((d["asterisk"]["versao"], len(d["ramais"]), len(d["troncos"]), len(d["filas"])), ("13.22.0", 5, 3, 1))
        self.assertEqual(d["ramais"][0]["aparelho"], "Fanvil X1S 2.4.12")
        self.assertEqual(d["saude"]["disco_pct"], 91.5)
        self.assertEqual(d["saude"]["ultimo_backup_no_pabx"], "2026-01-01T00:00:00")
        self.assertIn("relogio_lido_ha_s", d["saude"])
        self.assertEqual(falso.comandos.count("sip show peer 100"), 1)   # aparelho guardado entre os ciclos
        self.assertTrue(all(c.split()[0] in ("core", "database", "sip", "pjsip", "dialplan", "queue") and "show" in c
                            for c in falso.comandos))

    def test_saude_guardada_entre_ciclos_e_comandos_a_cada_ciclo(self):
        falso = self._falso()
        paginas = []
        get_original = falso.get

        def get(url, **kw):
            paginas.append(url)
            return get_original(url, **kw)

        falso.get = get
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso):
            primeiro = status_pabx.coletar_pabx(EQ)
            telas = sum(1 for u in paginas if "SystemResources" in u or "time_config" in u)
            segundo = status_pabx.coletar_pabx(EQ)
        self.assertEqual(sum(1 for u in paginas if "SystemResources" in u or "time_config" in u), telas)
        self.assertEqual(falso.comandos.count("sip show peers"), 2)
        self.assertEqual(segundo["saude"]["disco_pct"], primeiro["saude"]["disco_pct"])
        self.assertGreaterEqual(segundo["saude"]["relogio_lido_ha_s"], primeiro["saude"]["relogio_lido_ha_s"])

    def test_periodica_pula_lido_ha_pouco_e_pedida_le_de_novo(self):
        chamadas = []
        with mock.patch.object(status_pabx, "_ler_equipamento", side_effect=lambda eq: chamadas.append(1) or {"nome": "x"}):
            self.assertIsNotNone(status_pabx.coletar_pabx(EQ, periodico=True))
            self.assertIsNone(status_pabx.coletar_pabx(EQ, periodico=True))
            self.assertEqual(status_pabx.coletar_status_pabx([EQ], periodico=True), [])
            self.assertIsNotNone(status_pabx.coletar_pabx(EQ))
        self.assertEqual(len(chamadas), 2)

    def test_intervalo_adaptativo(self):
        self.assertEqual(status_pabx.proxima_espera(3, True), 30)
        self.assertEqual(status_pabx.proxima_espera(40, True), 80)
        self.assertEqual(status_pabx.proxima_espera(400, True), 300)
        self.assertEqual(status_pabx.proxima_espera(1, False), 300)
        enviados = []
        espera = status_pabx.ciclo_periodico(lambda: [EQ], enviados.append,
                                             coletar=lambda eqs, periodico: [{"nome": "x"}])
        self.assertEqual((espera, enviados), (30, [[{"nome": "x"}]]))

    def test_sessao_expirada_entra_de_novo(self):
        falso = self._falso()
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso):
            status_pabx.coletar_status_pabx([EQ])
            falso.logado = False
            original = falso.post

            def post(url, data=None, **kw):
                if "txtCommand" in data and not falso.logado:
                    return Resp(TELA_LOGIN)
                return original(url, data=data, **kw)

            falso.post = post
            d = status_pabx.coletar_status_pabx([EQ])[0]
        self.assertIsNone(d["erro"])

    def test_senha_recusada_espera_antes_de_insistir(self):
        falso = IssabelFalso(senha="outra")
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso) as nova:
            primeiro = status_pabx.coletar_pabx(EQ)
            segundo = status_pabx.coletar_pabx(EQ)
        self.assertEqual(primeiro["erro"], segundo["erro"])
        self.assertIn("recusou", primeiro["erro"])
        self.assertEqual(nova.call_count, 1)

    def test_asterisk_parado(self):
        falso = self._falso()
        original = falso.post

        def post(url, data=None, **kw):
            if data.get("txtCommand") == "core show version":
                return Resp("<pre>Unable to connect to remote asterisk (does /var/run/asterisk/asterisk.ctl exist?)</pre>")
            return original(url, data=data, **kw)

        falso.post = post
        with mock.patch.object(issabel, "_nova_sessao", return_value=falso):
            d = status_pabx.coletar_pabx(EQ)
        self.assertEqual((d["erro"], d["asterisk"], d["ramais"]), (None, {"ativo": False}, []))


if __name__ == "__main__":
    unittest.main()
