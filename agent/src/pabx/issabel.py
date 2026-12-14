"""Backup do PABX Issabel pela interface web (menu backup_restore): gera o .tar completo, baixa e apaga do PABX o
arquivo que ele mesmo criou. No agente Windows o arquivo vai para o disco; no túnel do agente do Mikrotik fica em
memória ou é lido em blocos (e só é apagado do PABX depois que o servidor confirma o recebimento).

A leitura do estado do PABX (ramais, troncos, filas e saúde) fica em `src/pabx/issabel_status.py`."""
import html
import logging
import re
from pathlib import Path

import requests
import urllib3

# Desativa avisos de certificado SSL (o Issabel usa certificado autoassinado)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

COOKIE_SESSAO = "issabelSession"
# O Issabel monta o nome como issabelbackup-<data e hora>-<1º e último caractere da sessão>.tar
_RE_NOME_GERADO = re.compile(r"issabelbackup-\d{14}-(\w{2})\.tar")
_RE_TELA_LOGIN = re.compile(r"name=[\"']input_pass[\"']")
_FALHAS_AO_GERAR = (   # mensagens do módulo backup_restore nos idiomas do Issabel
    "Could not generate backup file",
    "Não foi possível gerar o arquivo de backup",
    "No se pudo generar archivo de respaldo",
)


class ErroPabx(Exception):
    """Falha com mensagem pronta para o painel (vira o `motivo` do resultado)."""


def _url_base(ip: str) -> str:
    return ip if ip.startswith("http") else f"https://{ip}"


def _nova_sessao(host: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": f"{host}/index.php?menu=backup_restore"
    })
    s.cookies.set("lang", "pt_BR")
    return s


def _url_download(host: str, filename: str) -> str:
    return f"{host}/index.php?menu=backup_restore&action=download_file&file_name={filename}&rawmode=yes"


def tela_de_login(texto: str) -> bool:
    """A página devolvida é a de login (credencial recusada ou sessão expirada)?"""
    return bool(_RE_TELA_LOGIN.search(texto or ""))


def login(session: requests.Session, host: str, user: str, password: str) -> bool:
    """Autentica no Issabel. False quando o Issabel devolve a tela de login de novo (usuário ou senha recusados)."""
    login_url = f"{host}/index.php"
    payload = {
        "input_user": user,
        "input_pass": password,
        "submit_login": "Submit"
    }
    resp = session.post(login_url, data=payload, verify=False, timeout=15)
    return resp.status_code == 200 and not tela_de_login(resp.text)


def listar_backups(session: requests.Session, host: str) -> list | None:
    """Nomes dos backups guardados no PABX (primeira página, mais novos primeiro). None se não deu para ler."""
    try:
        resp = session.get(f"{host}/index.php?menu=backup_restore", verify=False, timeout=180)
        if resp.status_code != 200 or tela_de_login(resp.text):
            return None
    except requests.RequestException:
        return None
    return list(dict.fromkeys(m.group(0) for m in _RE_NOME_GERADO.finditer(resp.text)))


def disparar_backup(session: requests.Session, host: str) -> str:
    """Dispara a criacao do backup completo e retorna o nome do arquivo .tar gerado."""
    backup_url = f"{host}/index.php?menu=backup_restore"

    payload = {
        "process": "Executar",
        "backup_total": "on",
        "backup_endpoint": "on",
        "ep_db": "ep_db",
        "ep_config_files": "ep_config_files",
        "backup_fax": "on",
        "fx_db": "fx_db",
        "fx_pdf": "fx_pdf",
        "backup_email": "on",
        "em_db": "em_db",
        "em_mailbox": "em_mailbox",
        "backup_asterisk": "on",
        "as_db": "as_db",
        "as_config_files": "as_config_files",
        "as_monitor": "as_monitor",
        "as_voicemail": "as_voicemail",
        "as_sounds": "as_sounds",
        "as_mohmp3": "as_mohmp3",
        "as_dahdi": "as_dahdi",
        "backup_others": "on",
        "sugar_db": "sugar_db",
        "vtiger_db": "vtiger_db",
        "a2billing_db": "a2billing_db",
        "mysql_db": "mysql_db",
        "menus_permissions": "menus_permissions",
        "backup_others_new": "on",
        "calendar_db": "calendar_db",
        "address_db": "address_db",
        "conference_db": "conference_db",
        "eop_db": "eop_db",
        "option_url": "backup",
        "backup_file": ""
    }

    logging.info("  Disparando a criacao do backup no servidor...")
    resp = session.post(backup_url, data=payload, verify=False, timeout=600)

    texto = html.unescape(resp.text or "")
    if tela_de_login(texto):
        raise ErroPabx("a sessão do Issabel caiu antes de gerar o backup")
    # A mensagem de falha também traz o nome do arquivo: tem de ser conferida antes
    if any(m in texto for m in _FALHAS_AO_GERAR):
        raise ErroPabx("o Issabel não conseguiu gerar o backup (ver Sistema > Backup/Restauração no PABX)")

    # 1. Tenta achar o nome do arquivo diretamente pelo padrão do Issabel no HTML retornado
    # (Tornado mais flexível para suportar sufixos como -ab.tar do servidor mock)
    match = re.search(r"(issabelbackup-\d{14}[a-zA-Z0-9_-]*\.tar)", texto)
    if match:
        return match.group(1)

    # 2. Alternativa via regex no link de download (ou id)
    link_match = re.search(r"(?:file_name|id)=(issabelbackup-[^&\"']+)", texto)
    if link_match:
        return link_match.group(1)

    logging.error(f"  Resposta do Issabel sem o nome do arquivo (HTTP {resp.status_code}, {len(texto)} caracteres).")
    raise ErroPabx("o Issabel respondeu sem o nome do backup gerado")


def arquivo_criado_agora(session: requests.Session, filename: str, existentes_antes: list | None) -> bool:
    """O arquivo é com certeza o que ESTA sessão acabou de criar? Só esse pode ser apagado: o nome segue o padrão do
    Issabel, o sufixo é o da nossa sessão e ele não estava na lista antes do disparo."""
    m = _RE_NOME_GERADO.fullmatch(filename or "")
    if not m or (existentes_antes is not None and filename in existentes_antes):
        return False
    sessoes = [c.value for c in session.cookies if c.name == COOKIE_SESSAO and c.value]
    return any(m.group(1) == s[0] + s[-1] for s in sessoes)


def apagar_backup(session: requests.Session, host: str, filename: str, user: str, password: str) -> bool:
    """Apaga do PABX o backup gerado nesta execução (o chamador já conferiu com `arquivo_criado_agora`). Nunca
    levanta: se não der, o arquivo fica no PABX e o backup continua valendo."""
    if not _RE_NOME_GERADO.fullmatch(filename or ""):
        return False
    try:
        if listar_backups(session, host) is None and not login(session, host, user, password):
            logging.warning(f"  [PABX] {filename} ficou no PABX: não foi possível entrar de novo para apagar.")
            return False
        session.post(f"{host}/index.php?menu=backup_restore", verify=False, timeout=180,
                     data={f"chk[{filename}]": "on", "delete_backup": "Delete"})
        restantes = listar_backups(session, host)
    except Exception as e:
        logging.warning(f"  [PABX] {filename} ficou no PABX: falha ao apagar ({type(e).__name__}).")
        return False
    if restantes is None or filename in restantes:
        logging.warning(f"  [PABX] {filename} ficou no PABX: o Issabel não confirmou a exclusão.")
        return False
    logging.info(f"  [PABX] {filename} apagado do PABX (arquivo criado por este backup).")
    return True


def _abrir_download(session: requests.Session, host: str, filename: str):
    """GET do arquivo gerado, em fluxo, pedindo o corpo sem compressão (o tamanho do Content-Length tem de bater
    com os bytes lidos). Devolve a resposta (aberta)."""
    resp = session.get(_url_download(host, filename), stream=True, verify=False, timeout=60, headers={"Accept-Encoding": "identity"})
    resp.raise_for_status()
    return resp


def _tamanho_resposta(resp) -> int | None:
    try:
        n = int(resp.headers.get("Content-Length", ""))
        return n if n >= 0 and not resp.headers.get("Content-Encoding") else None
    except (TypeError, ValueError):
        return None


def _conferir_inicio(bloco: bytes) -> None:
    if bloco.lstrip()[:1] == b"<":
        raise ErroPabx("o Issabel devolveu uma página no lugar do arquivo de backup")


def baixar_backup(session: requests.Session, host: str, filename: str, destino: Path):
    """Baixa o arquivo gerado em blocos e confere o conteúdo e o tamanho. Download incompleto não fica no disco."""
    logging.info(f"  Iniciando download de: {filename}")
    resp = _abrir_download(session, host, filename)
    tamanho = _tamanho_resposta(resp)
    lidos = 0
    try:
        with open(destino, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    if not lidos:
                        _conferir_inicio(chunk)
                    f.write(chunk)
                    lidos += len(chunk)
        if not lidos:
            raise ErroPabx("o arquivo de backup veio vazio")
        if tamanho is not None and lidos != tamanho:
            raise ErroPabx(f"download incompleto ({lidos} de {tamanho} bytes)")
    except Exception:
        Path(destino).unlink(missing_ok=True)
        raise
    finally:
        resp.close()


def motivo_da_falha(erro: Exception) -> str:
    """Texto curto para o painel explicar por que a conversa com o PABX falhou."""
    if isinstance(erro, ErroPabx):
        return str(erro)
    if isinstance(erro, requests.Timeout):
        return "o PABX demorou demais para responder"
    if isinstance(erro, requests.ConnectionError):
        return "não foi possível conectar ao PABX (rede ou serviço web fora do ar)"
    if isinstance(erro, requests.HTTPError):
        codigo = getattr(erro.response, "status_code", None)
        return f"o PABX respondeu HTTP {codigo}"
    return f"{type(erro).__name__}: {erro}"[:300]


def _erro(nome: str, motivo: str) -> dict:
    logging.error(f"  [PABX] {nome}: {motivo}", extra={"enviar_servidor": True})
    return {"nome": nome, "status": "ERRO", "cameras": None, "motivo": motivo}


def _gerar_backup(session: requests.Session, host: str, user: str, password: str) -> tuple:
    """Entra no Issabel e gera o backup. Devolve (nome_do_arquivo, pode_apagar)."""
    if not login(session, host, user, password):
        raise ErroPabx("o Issabel recusou o usuário ou a senha")
    antes = listar_backups(session, host)
    nome_arquivo = disparar_backup(session, host)
    logging.info(f"  Backup gerado com sucesso: {nome_arquivo}")
    return nome_arquivo, arquivo_criado_agora(session, nome_arquivo, antes)


def realizar_backup_issabel(equipamento: dict, pasta_data: Path) -> dict:
    nome = equipamento.get("name", "PABX_Issabel")
    ip = equipamento.get("ip")
    user = equipamento.get("username")
    pwd = equipamento.get("password")
    if not ip:
        return _erro(nome, "IP do PABX não informado")
    host = _url_base(ip)

    logging.info(f"\n{'='*50}\n{nome} [PABX Issabel] (IP: {ip})\n{'='*50}")

    s = _nova_sessao(host)

    try:
        if equipamento.get("_somente_verificar"):
            try:
                if not login(s, host, user, pwd):
                    raise ErroPabx("o Issabel recusou o usuário ou a senha")
                motivo = "Só verificação: PABX acessível; o completo fica guardado no servidor e é refeito quando pedido no painel."
                logging.info(f"  [PABX] {nome}: {motivo}")
                return {"nome": nome, "status": "OK", "cameras": None, "motivo": motivo}
            finally:
                s.close()

        nome_arquivo, pode_apagar = _gerar_backup(s, host, user, pwd)

        arquivo_destino = pasta_data / nome_arquivo
        baixar_backup(s, host, nome_arquivo, arquivo_destino)
        logging.info(f"  Download concluido com sucesso: {nome_arquivo}")
        if pode_apagar:
            apagar_backup(s, host, nome_arquivo, user, pwd)

        return {"nome": nome, "status": "OK", "cameras": None}
    except Exception as e:
        return _erro(nome, motivo_da_falha(e))
    finally:
        s.close()


def preparar_backup_issabel_tunel(equipamento: dict, limite_memoria: int) -> dict:
    """Túnel do Mikrotik: nada em disco. Gera o backup no Issabel e baixa o .tar:
    - com Content-Length até `limite_memoria`: o arquivo fica em memória (e a nova tentativa do túnel não baixa de novo);
    - maior, ou sem Content-Length: devolve a origem "http" (`abrir_fluxo`), lida em blocos direto para o ZIP; sem
      Content-Length não há conferência de tamanho, mas o download precisa terminar sem erro.
    O arquivo só é apagado do PABX depois que o envio ao servidor é confirmado (`_apos_envio`): até lá a única cópia
    é a do PABX.
    Devolve {"nome", "status": "PRONTO"|"ERRO", "arquivos_origem": [(BackupFile, nome_no_zip)]}."""
    from src.backup.file_manager.models import BackupFile

    nome = equipamento.get("name", "PABX_Issabel")
    ip = equipamento.get("ip")
    user = equipamento.get("username")
    pwd = equipamento.get("password")
    if not ip or not user:
        return _erro(nome, "faltam o IP ou o usuário do PABX")
    host = _url_base(ip)

    logging.info(f"{'='*50} {nome} [PABX Issabel / túnel] (IP: {ip}) {'='*50}")
    s = _nova_sessao(host)
    try:
        if equipamento.get("_somente_verificar"):
            try:
                if not login(s, host, user, pwd):
                    raise ErroPabx("o Issabel recusou o usuário ou a senha")
                motivo = "Só verificação: PABX acessível; o completo fica guardado no servidor e é refeito quando pedido no painel."
                logging.info(f"  [PABX] {nome}: {motivo}")
                return {"nome": nome, "status": "OK", "cameras": None, "motivo": motivo}
            finally:
                s.close()

        nome_arquivo, pode_apagar = _gerar_backup(s, host, user, pwd)

        resp = _abrir_download(s, host, nome_arquivo)
        tamanho = _tamanho_resposta(resp)
        if tamanho is not None and tamanho <= limite_memoria:
            try:
                dados = b"".join(c for c in resp.iter_content(chunk_size=1024 * 1024) if c)
            finally:
                resp.close()
            if len(dados) != tamanho:
                raise ErroPabx(f"download incompleto ({len(dados)} de {tamanho} bytes)")
            _conferir_inicio(dados[:64])
            bf = BackupFile(path=Path(nome_arquivo), file_type="PABX_TAR", dados=dados)
            logging.info(f"  [PABX] {nome}: {nome_arquivo} em memória ({tamanho:,} bytes).")
        else:
            resp.close()        # grande ou sem tamanho: relido em blocos na hora de montar o ZIP

            def abrir_fluxo():
                r = _abrir_download(s, host, nome_arquivo)

                def blocos():
                    try:
                        primeiro = True
                        for c in r.iter_content(chunk_size=1024 * 1024):
                            if c:
                                if primeiro:
                                    _conferir_inicio(c)
                                    primeiro = False
                                yield c
                    finally:
                        r.close()
                return blocos(), _tamanho_resposta(r)

            bf = BackupFile(path=Path(nome_arquivo), file_type="PABX_TAR", abrir_fluxo=abrir_fluxo)
            logging.info(f"  [PABX] {nome}: {nome_arquivo} será lido em blocos "
                         f"({'tamanho informado ' + format(tamanho, ',') if tamanho is not None else 'sem Content-Length'}).")
        resultado = {"nome": nome, "status": "PRONTO", "arquivos_origem": [(bf, nome_arquivo)], "cameras": None}
        if pode_apagar:
            resultado["_apos_envio"] = [lambda: apagar_backup(s, host, nome_arquivo, user, pwd)]
        return resultado
    except Exception as e:
        return _erro(nome, motivo_da_falha(e))
