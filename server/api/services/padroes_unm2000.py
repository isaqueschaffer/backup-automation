"""Padrões de acesso da UNM2000 (FiberHome) usados quando o equipamento não tem os seus (desde 21/12/2026).

- Telnet da OLT: usuário, senha e enable `GEPON` (o padrão de fábrica da FiberHome).
- API da UNM2000 (exportação do backup quando a cópia da pasta está antiga, agente >= 1.2.11): usuário `Admin` e a
  senha padrão gravada nas Configurações do sistema pelo super admin (Setting `unm2000_api_senha`, cifrada). A senha
  não fica no código: este repositório é espelhado num público.

O admin troca qualquer um no formulário do equipamento; em branco vale o padrão. Os padrões só entram na config que
vai para o agente (e nas tarefas de ONU), nunca no banco do equipamento.
"""
from typing import Any, Optional

from services.crypto_service import decrypt, encrypt
from services.segredos_config import config_extra_para_agente

TELNET_PADRAO = "GEPON"
API_USUARIO_PADRAO = "Admin"
CHAVE_API_USUARIO = "unm2000_api_usuario"
CHAVE_API_SENHA = "unm2000_api_senha"


def eh_unm2000(tipo: Optional[str], cfg: Any) -> bool:
    """OLT da UNM2000: fabricante com "unm" ou sem fabricante (o padrão do formulário e do agente)."""
    if (tipo or "").upper() != "OLT":
        return False
    cfg = cfg if isinstance(cfg, dict) else {}
    fabricante = str(cfg.get("fabricante_olt") or cfg.get("fabricante") or "").lower().strip()
    return not fabricante or "unm" in fabricante


def _setting(db, chave: str) -> Optional[str]:
    from models import Setting
    linha = db.query(Setting).filter(Setting.key == chave).first()
    return linha.value if linha and linha.value else None


def api_padrao(db) -> tuple:
    """(usuario, senha) padrão da API da UNM2000; senha None quando não foi gravada nas Configurações."""
    usuario = (_setting(db, CHAVE_API_USUARIO) or "").strip() or API_USUARIO_PADRAO
    senha = None
    cifrada = _setting(db, CHAVE_API_SENHA)
    if cifrada:
        try:
            senha = decrypt(cifrada)
        except Exception:
            senha = None
    return usuario, senha


def gravar_api_padrao(db, usuario: Optional[str] = None, senha: Optional[str] = None) -> None:
    """Grava o padrão (usuário em texto, senha cifrada). Valor em branco/None mantém o atual. Não faz commit."""
    from models import Setting
    for chave, valor in ((CHAVE_API_USUARIO, (usuario or "").strip()), (CHAVE_API_SENHA, senha or "")):
        if not valor:
            continue
        if chave == CHAVE_API_SENHA:
            valor = encrypt(valor)
        linha = db.query(Setting).filter(Setting.key == chave).first()
        if linha:
            linha.value = valor
        else:
            db.add(Setting(key=chave, value=valor))


def com_padroes(tipo: Optional[str], cfg: Any, db=None) -> Any:
    """Config já aberta (senhas em texto) com os padrões da UNM2000 nos campos vazios. `db` None = só o Telnet."""
    if not isinstance(cfg, dict) or not eh_unm2000(tipo, cfg):
        return cfg
    saida = dict(cfg)
    senha_propria = bool(str(saida.get("telnet_senha") or "").strip())
    if not str(saida.get("telnet_usuario") or "").strip():
        saida["telnet_usuario"] = TELNET_PADRAO
    if not senha_propria:
        saida["telnet_senha"] = TELNET_PADRAO
    # Enable vazio com senha própria continua vazio: o agente usa a senha do Telnet (regra de antes)
    if not str(saida.get("telnet_enable") or "").strip() and not senha_propria:
        saida["telnet_enable"] = TELNET_PADRAO
    if db is not None:
        usuario, senha = api_padrao(db)
        if not str(saida.get("api_usuario") or "").strip():
            saida["api_usuario"] = usuario
        if not saida.get("api_senha") and senha:
            saida["api_senha"] = senha
    return saida


def config_para_agente(equipamento, db=None) -> Any:
    """`config_extra_para_agente` + os padrões da UNM2000."""
    return com_padroes(equipamento.tipo, config_extra_para_agente(equipamento.config_extra or {}) or {}, db)
