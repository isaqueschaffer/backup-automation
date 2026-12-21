# -*- coding: utf-8 -*-
"""
Módulo OLT — Backup de Arquivos (UNM2000 e Huawei)
Refatorado para utilizar a nova arquitetura baseada em FileManager.
"""

import logging
from pathlib import Path
from src.backup.file_manager.manager import FileManager
from src.backup.file_manager.models import BackupStatus
from src.olt.unm2000_api import exportar_configuracao_unm2000, exportar_no_manual

# ============================================================
# FUNÇÃO PRINCIPAL — chamada pelo backup_job.py
# ============================================================

def realizar_backup_olt(equipamento: dict, pasta_destino: Path, conf: dict = None, trigger: str = "scheduled",
                        somente_preparar: bool = False) -> dict:
    """
    Realiza o backup de uma OLT baseada em arquivos locais (UNM2000 ou Huawei).
    No gatilho manual, com a opção antiga `exportar_no_manual`, pede uma exportação nova ao UNM2000 antes de copiar.
    Desde a 1.2.11, em qualquer gatilho, se o zip mais recente da pasta estiver antigo (BACKUP_ANTIGO: a UNM2000
    parou de exportar sozinha), pede uma exportação pela API da UNM2000 e confere a pasta de novo.
    O equipamento deve ter em config_extra:
        pasta_origem: str — caminho de onde exportam os backups

    Retorna dict com status, nome, arquivos processados, etc.
    """
    
    # Determina qual parser usar baseado no fabricante configurado
    config_extra = equipamento.get("config_extra") or {}
    fabricante = (
        equipamento.get("fabricante")
        or config_extra.get("fabricante_olt")
        or config_extra.get("fabricante")
        or ""
    ).lower().strip()
    
    # Fallback
    if not fabricante or fabricante == "olt":
        nome_lower = (equipamento.get("name") or "").lower()
        if "huawei" in nome_lower:
            fabricante = "huawei"
        else:
            fabricante = "unm2000"
            
    tipo_parser = "HUAWEI" if "huawei" in fabricante else "UNM2000"
    
    unm_local = (
        tipo_parser == "UNM2000"
        and (equipamento.get("tipo") or "").upper() == "OLT"
        and not somente_preparar  # agente do Mikrotik: a API da UNM2000 é local ao servidor dela
    )
    if unm_local and trigger == "manual" and not equipamento.get("_somente_verificar") and exportar_no_manual(equipamento):
        if exportar_configuracao_unm2000(equipamento) is False:
            return {"nome": equipamento.get("name", "UNM2000"), "status": "ERRO", "cameras": None}

    # A verificação de Hash pode ser opcional através de config
    check_hash = config_extra.get("validar_hash", True)
    if isinstance(check_hash, str):
        check_hash = check_hash.lower() == "true"
        
    fm = FileManager(check_hash=check_hash)
    resultado = fm.process_equipment(equipamento, pasta_destino, tipo_parser, conf, somente_preparar=somente_preparar)
    if unm_local and isinstance(resultado, dict) and resultado.get("status") == BackupStatus.ANTIGO.value:
        resultado = _exportar_e_conferir(fm, equipamento, pasta_destino, tipo_parser, conf, resultado)
    return resultado


def _exportar_e_conferir(fm, equipamento, pasta_destino, tipo_parser, conf, resultado: dict) -> dict:
    """Cópia antiga: pede uma exportação à UNM2000 e processa a pasta de novo. Sem usuário/senha da API ou com
    falha na exportação, fica o resultado ANTIGO (com o motivo)."""
    logging.warning("  [UNM2000] O backup mais recente da pasta está antigo: pedindo uma exportação à UNM2000.")
    gerou = exportar_configuracao_unm2000(equipamento, descricao="Backup Trilan (copia antiga)")
    if gerou is None:
        return resultado
    if not gerou:
        resultado = dict(resultado)
        resultado["motivo"] = ("Backup antigo na pasta e a UNM2000 não gerou um novo pela API "
                               "(veja o histórico; reiniciar os serviços da UNM2000 costuma resolver).")
        return resultado
    novo = fm.process_equipment(equipamento, pasta_destino, tipo_parser, conf)
    if isinstance(novo, dict) and novo.get("status") != BackupStatus.ANTIGO.value:
        logging.info("  [UNM2000] Exportação nova copiada.")
    return novo
