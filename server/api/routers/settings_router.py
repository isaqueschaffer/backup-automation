"""Configurações do sistema (SMTP, retenção) e troca da senha do login legado. Só o super admin (verify_admin_token)."""
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import verify_admin_token
from config import settings
from database import get_db
from models import Setting
from routers.auth_router import CHAVE_SENHA_ADMIN, gravar_senha_admin
from schemas import SettingsResponse
from services import senhas
from services.smtp_segredo import CHAVE as CHAVE_SENHA_SMTP, cifrar_senha_smtp
from services.email_service import resend_ativo
from services import padroes_unm2000

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

ALLOWED_KEYS = {"smtp_server", "smtp_port", "smtp_email", "smtp_password", "retention_days"}
# A tela de Configurações manda a NOVA senha do administrador da plataforma (texto) nesta chave. Ela nunca é gravada
# como veio: vira hash bcrypt (routers.auth_router.gravar_senha_admin). Um valor já em formato de hash é recusado,
# para ninguém trocar a senha gravando um hash escolhido por ele. O GET nunca devolve a chave.


def _resposta(db: Session) -> SettingsResponse:
    """Configurações gravadas, sem as senhas (SMTP e administrador)."""
    rows = {r.key: r.value for r in db.query(Setting).all()}
    return SettingsResponse(
        smtp_server=rows.get("smtp_server"),
        smtp_port=rows.get("smtp_port"),
        smtp_email=rows.get("smtp_email"),
        retention_days=rows.get("retention_days"),
        resend_ativo=resend_ativo(),
        resend_remetente=((settings.RESEND_FROM or "").strip() or rows.get("smtp_email")) if resend_ativo() else None,
        unm2000_api_usuario=(rows.get(padroes_unm2000.CHAVE_API_USUARIO) or padroes_unm2000.API_USUARIO_PADRAO),
        unm2000_api_senha_definida=bool(rows.get(padroes_unm2000.CHAVE_API_SENHA)),
    )


@router.get("", response_model=SettingsResponse, dependencies=[Depends(verify_admin_token)])
def get_settings(db: Session = Depends(get_db)):
    """Configurações do sistema (SMTP, retenção dos backups)."""
    return _resposta(db)


@router.put("", response_model=SettingsResponse, dependencies=[Depends(verify_admin_token)])
def update_settings(body: Dict[str, str], db: Session = Depends(get_db)):
    """Altera as configurações do sistema (SMTP, retenção, login padrão da API da UNM2000)."""
    nova_senha_admin = body.get(CHAVE_SENHA_ADMIN)
    if nova_senha_admin:
        if senhas.eh_hash_bcrypt(nova_senha_admin):
            raise HTTPException(status_code=422, detail="Informe a nova senha, não um hash.")
        try:
            gravar_senha_admin(db, nova_senha_admin)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    # Padrão do login na API da UNM2000 (exportação quando o backup da pasta está antigo); em branco mantém o atual
    padroes_unm2000.gravar_api_padrao(db, body.get(padroes_unm2000.CHAVE_API_USUARIO),
                                      body.get(padroes_unm2000.CHAVE_API_SENHA))
    for key, value in body.items():
        if key not in ALLOWED_KEYS:
            continue
        if key == CHAVE_SENHA_SMTP:
            if not value:
                continue  # em branco = manter a senha atual (o painel só manda a senha quando ela muda)
            value = cifrar_senha_smtp(value)  # nunca em texto puro no banco (item 6.8, 14/12/2026)
        row = db.query(Setting).filter(Setting.key == key).first()
        if row:
            row.value = value
        else:
            db.add(Setting(key=key, value=value))
    db.commit()
    return _resposta(db)
