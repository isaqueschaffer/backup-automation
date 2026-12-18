import logging
import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, Any

from src.backup.file_manager.models import BackupStatus
from src.backup.file_manager.utils import get_agent_date, sanitize_name
from src.backup.file_manager.parsers import BaseParser, UNM2000Parser, HuaweiParser, HikCentralParser
from src.backup.file_manager.validators import Validator
from src.backup.file_manager.copier import SafeCopier

def _gerar_mapa_vms(is_ok: bool) -> tuple:
    """Retorna (total_dias, mapa_15, dias_com_gravacao) para equipamentos VMS (Digifort/Defense)."""
    hoje = datetime.now().date()
    dias_15 = [(hoje - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(15)]
    if is_ok:
        return 15, "█" * 15, dias_15
    return 0, "░" * 15, []

def _resumos_gravacao_digifort(pasta_gravacoes: str, cameras_servidor=None):
    """Resumo de gravacao de cada camera lido dos arquivos de indice do Digifort: {chave da pasta: resumo ou None}.
    As pastas vem do caminho completo de cada camera da Galeria (coluna "Diretorio de gravacao" da planilha) e,
    para as demais, das subpastas de `pasta_gravacoes` ("Local de gravacao", planilhas sem essa coluna).
    None (no lugar do dict) = nenhuma das duas fontes: o chamador usa o ping, como antes.
    Configurada mas ilegivel/inexistente devolve {} (as cameras ficam NAO_VERIFICADO, nunca 'gravando' por engano)."""
    from src.vms.digifort_gravacoes import pastas_das_cameras
    raiz = (pasta_gravacoes or "").strip()
    absolutas = pastas_das_cameras(cameras_servidor)
    if not raiz and not absolutas:
        return None
    try:
        from src.core.config import DIR_AGENT
        from src.vms.digifort_gravacoes import (calcular_gravacoes_pastas, caminho_cache, listar_pastas_cameras,
                                                resumir_camera)
        hoje, agora = date.today(), datetime.now()
        # Subpasta da raiz que tambem e o caminho completo de uma camera entra uma vez so (pela camera)
        ja_vinculadas = {str(p).rstrip("\\/").lower() for p in absolutas.values()}
        pastas = {nome: p for nome, p in (listar_pastas_cameras(raiz).items() if raiz else [])
                  if str(p).rstrip("\\/").lower() not in ja_vinculadas}
        pastas.update(absolutas)
        chave_cache = raiz if not absolutas else raiz + "|" + "|".join(sorted(absolutas))
        brutos = calcular_gravacoes_pastas(pastas, hoje, cache=caminho_cache(chave_cache, DIR_AGENT))
        if not brutos:
            logging.warning(f"  [DIGIFORT] Nenhuma pasta de camera (com Dados e Indices) em: {raiz}")
        return {nome: (resumir_camera(por_dia, hoje, agora) if por_dia is not None else None)
                for nome, por_dia in brutos.items()}
    except Exception:
        logging.warning("  [DIGIFORT] Falha ao calcular o tempo de gravacao pelos arquivos.", exc_info=True)
        return {}


def _gravacao_digifort(nome_cam: str, is_ok: bool, resumos, usadas: set) -> tuple:
    """(total_dias, mapa, dias_com_gravacao, status_gravacao, pasta) de uma camera do Digifort.
    `pasta` e o nome da pasta de gravacao usada (None = nenhuma pasta com o nome da camera, ou pasta de gravacoes
    nao configurada: o chamador so informa a pasta no relatorio quando ela esta configurada)."""
    if resumos is None:  # pasta de gravacoes nao configurada: so o ping diz se esta gravando
        total_dias, mapa, dias = _gerar_mapa_vms(is_ok)
        return total_dias, mapa, dias, "COM_GRAVACAO" if is_ok else "SEM_GRAVACAO", None
    from src.vms.digifort_gravacoes import casar_pasta
    pasta = casar_pasta(nome_cam, resumos)
    if pasta:
        usadas.add(pasta)
    resumo = resumos.get(pasta) if pasta else None
    if resumo is None:  # sem pasta para a camera (ou leitura incompleta): nao da para afirmar nada
        return 0, "", [], "NAO_VERIFICADO", pasta
    return resumo["total_dias"], resumo["mapa"], resumo["dias_com_gravacao"], resumo["status_gravacao"], pasta


def _cameras_pelas_pastas(resumos: dict, cameras_servidor: list, ping) -> tuple:
    """Cameras do Digifort a partir das pastas de gravacao (nome da pasta = nome da camera), sem export/CSV.
    A camera da Galeria vinculada a pasta (pelo vinculo salvo ou pelo nome) da o nome de exibicao e o IP; sem IP
    nao ha ping e a comunicacao fica NAO_VERIFICADO. Cameras da Galeria sem pasta entram como NAO_VERIFICADO.
    Retorna (status_cameras, cameras_para_captura)."""
    from concurrent.futures import ThreadPoolExecutor
    from src.vms.digifort_gravacoes import vincular_cameras_as_pastas

    por_pasta = vincular_cameras_as_pastas(cameras_servidor, resumos)
    vinculadas = {id(c) for c in por_pasta.values()}
    itens = [(pasta, resumos[pasta], por_pasta.get(pasta)) for pasta in resumos]
    itens += [(None, None, c) for c in (cameras_servidor or []) if id(c) not in vinculadas]

    ips = sorted({(c.get("ip") or "").strip() for _, _, c in itens if c and (c.get("ip") or "").strip()})
    with ThreadPoolExecutor(max_workers=16) as pool:
        respostas = dict(zip(ips, pool.map(ping, ips)))

    status_cameras, cameras_para_captura = [], []
    for n, (pasta, resumo, cam) in enumerate(itens, start=1):
        nome = (cam or {}).get("nome") or pasta
        ip = ((cam or {}).get("ip") or "").strip()
        online = respostas[ip] if ip else None
        if resumo is None:
            total_dias, mapa, dias, status_grav = 0, "", [], "NAO_VERIFICADO"
        else:
            total_dias, mapa, dias, status_grav = (
                resumo["total_dias"], resumo["mapa"], resumo["dias_com_gravacao"], resumo["status_gravacao"])
        status_cameras.append({
            "canal": n,
            "nome": nome,
            "ip": ip or "N/A",
            "online": online,
            "status_comunicacao": "NAO_VERIFICADO" if online is None else "ONLINE" if online else "OFFLINE",
            "status_gravacao": status_grav,
            "pasta_gravacao": pasta,
            "total_dias": total_dias,
            "mapa": mapa,
            "dias_com_gravacao": dias,
        })
        if ip and cam:
            cameras_para_captura.append(cam)
    return status_cameras, cameras_para_captura


def _capturar_imagens_noite(nome_equipamento: str, cameras_para_captura: list, conf: dict, status_cameras: list) -> None:
    """Imagem da noite via RTSP de cada camera; a imagem capturada vai para o status da camera de mesmo nome."""
    from src.camera.rtsp_client import capturar_imagens_noite_vms
    logging.info(f"  [DIGIFORT] Capturando imagem da noite de {len(cameras_para_captura)} camera(s) via RTSP...")
    capturar_imagens_noite_vms(nome_equipamento, cameras_para_captura, conf)
    por_nome = {(c.get("nome") or "").strip().lower(): c for c in cameras_para_captura}
    for st in status_cameras:
        cap = por_nome.get((st["nome"] or "").strip().lower())
        if cap and "imagem_noite" in cap:
            st["imagem_noite"] = cap["imagem_noite"]


class FileManager:
    def __init__(self, check_hash: bool = True):
        self.copier = SafeCopier(check_hash=check_hash)

    def process_equipment(self, equipamento: dict, pasta_destino: Path, tipo_parser: str, conf: dict = None,
                          somente_preparar: bool = False) -> Dict[str, Any]:
        """Backup do equipamento a partir da pasta de origem (ver _processar_backup).
        `somente_preparar` (agente do Mikrotik, que não grava nada): faz tudo até a verificação de estabilidade e
        devolve status "PRONTO" com `arquivos_origem` = [(BackupFile, nome_no_zip)] em vez de copiar para o disco;
        quem chamou lê esses arquivos em fluxo (backup/tunel.py). Não cria pastas nem lê o status das câmeras. No Digifort, o status das
        cameras (ping e tempo de gravacao) vai no relatorio em qualquer desfecho do backup, e nao so quando um
        backup novo foi copiado: BACKUP_ANTIGO, JA_PROCESSADO ou NAO_ENCONTRADO nao escondem mais as gravacoes."""
        resultado = self._processar_backup(equipamento, pasta_destino, tipo_parser, conf, somente_preparar)
        if somente_preparar:
            return resultado
        if (equipamento.get("tipo") or "").upper() == "DIGIFORT" and resultado.get("cameras") is None:
            try:
                pasta_destino.mkdir(parents=True, exist_ok=True)
                # A imagem da noite no backup agendado foi desativada (captura sob demanda pela Galeria do painel)
                resultado["cameras"] = self._status_cameras_digifort(
                    equipamento, pasta_destino, conf, [], capturar_imagens=False)
            except Exception:
                logging.warning("  [DIGIFORT] Falha ao obter o status das cameras.", exc_info=True)
        return resultado

    def _processar_backup(self, equipamento: dict, pasta_destino: Path, tipo_parser: str, conf: dict = None,
                          somente_preparar: bool = False) -> Dict[str, Any]:
        """
        Orquestra o backup de um equipamento lendo da pasta de origem.
        """
        nome_original = equipamento.get("name", "Equipamento_Desconhecido")
        nome_safe = sanitize_name(nome_original)
        
        config_extra = equipamento.get("config_extra", {})
        pasta_origem_str = config_extra.get("pasta_origem", "")
        # O Digifort usa a rotina de pasta do UNM2000, mas o log mostra o tipo real (antes saía "[UNM2000]")
        rotulo = "DIGIFORT" if (equipamento.get("tipo") or "").upper() == "DIGIFORT" else tipo_parser

        logging.info(f"\n{'='*50}\n{nome_original} [{rotulo}]\n{'='*50}")

        if not pasta_origem_str:
            logging.error(f"  [{rotulo}] config_extra.pasta_origem não informado.")
            return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}

        # Detecção de acesso remoto via SMB
        from src.backup.smb_storage import is_smb_path, parse_smb_target
        eq_ip = (equipamento.get("ip") or "").strip()
        smb_detectado = is_smb_path(pasta_origem_str, config_extra=config_extra, ip=eq_ip)

        # Túnel do Mikrotik com acesso_remoto="sftp": lê por SSH/SFTP (nada é criado na máquina do cliente).
        # O agente Windows ignora o campo e segue pelo caminho local/SMB de sempre.
        target_sftp = None
        if somente_preparar:
            from src.backup.sftp_origem import ErroSftp, PastaSftp, conexao_do_cadastro, usa_sftp
            if usa_sftp(config_extra):
                smb_detectado = False
                con, msg_sftp = conexao_do_cadastro(equipamento, config_extra)
                if con is None:
                    logging.error(f"  [SFTP] {msg_sftp}")
                    return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}
                try:
                    target_sftp = PastaSftp(con, pasta_origem_str)
                except ErroSftp as e:
                    logging.error(f"  [SFTP] {e}")
                    return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}
                logging.info(f"  [SFTP] Origem remota: {msg_sftp}, pasta {target_sftp.raiz}")

        target_smb = None
        if smb_detectado:
            smb_host = (
                config_extra.get("smb_host")
                or config_extra.get("nomes_db_host")
                or (eq_ip if eq_ip not in ("127.0.0.1", "localhost", "") else None)
            )
            smb_user = config_extra.get("smb_usuario") or equipamento.get("username") or os.environ.get("TRILAN_SMB_USER")
            smb_pass = config_extra.get("smb_senha") or equipamento.get("password") or os.environ.get("TRILAN_SMB_PASSWORD")
            try:
                smb_porta = int(config_extra.get("smb_porta") or 445)
            except (ValueError, TypeError):
                smb_porta = 445

            try:
                from src.backup.smb_ssh_provisioner import alvo_por_ssh, usa_provisionamento_ssh
                if usa_provisionamento_ssh(config_extra):
                    target_smb, msg_ssh = alvo_por_ssh(pasta_origem_str, smb_host, config_extra)
                    if target_smb is None:
                        logging.error(f"  [SMB/SSH] {msg_ssh}")
                        return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}
                    logging.info(f"  [SMB/SSH] {msg_ssh}")
                    from src.backup.smb_storage import SmbStorage
                    ok_smb, msg_smb, _ = SmbStorage().test_connection(target_smb)
                    if not ok_smb:
                        # usuário apagado ou senha trocada no cliente: recria por SSH uma vez
                        logging.warning(f"  [SMB/SSH] Acesso de leitura falhou ({msg_smb}); recriando o usuário por SSH...")
                        novo, msg_ssh = alvo_por_ssh(pasta_origem_str, smb_host, config_extra, forcar=True)
                        if novo is None:
                            logging.error(f"  [SMB/SSH] {msg_ssh}")
                            return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}
                        target_smb = novo
                        try:
                            import smbclient
                            smbclient.reset_connection_cache()  # descarta sessão com a senha antiga
                        except Exception:
                            pass
                else:
                    target_smb = parse_smb_target(
                        pasta_origem_str,
                        host=smb_host,
                        user=smb_user,
                        password=smb_pass,
                        port=smb_porta,
                    )
                logging.info(f"  [SMB] Origem remota configurada: {target_smb.unc_path}")
            except Exception as e:
                logging.error(f"  [SMB] Falha ao interpretar caminho SMB '{pasta_origem_str}': {e}")
                return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}

        pasta_origem = Path(pasta_origem_str)
        
        # Garante pasta de destino para este equipamento
        pasta_eq = pasta_destino
        if not somente_preparar:
            pasta_eq.mkdir(parents=True, exist_ok=True)

        parser = self._get_parser(tipo_parser)
        if not parser:
            logging.error(f"  [{rotulo}] Parser não suportado.")
            return {"nome": nome_original, "status": BackupStatus.ERRO.value, "cameras": None}

        # 1. Busca Backups (já ordenados do mais recente para o mais antigo)
        origem_busca = target_sftp or target_smb or pasta_origem
        grupos = parser.find_backups(origem_busca)
        
        if not grupos:
            logging.error(f"  [{rotulo}] Nenhum backup encontrado em: "
                          f"{getattr(origem_busca, 'unc_path', None) or getattr(origem_busca, 'raiz', None) or origem_busca}")
            return {"nome": nome_original, "status": BackupStatus.NAO_ENCONTRADO.value, "cameras": None}

        # 2. Avalia o grupo mais recente
        grupo_recente = grupos[0]
        data_agente = get_agent_date()
        is_huawei = isinstance(parser, HuaweiParser)
        
        logging.info(f"  Data esperada: {data_agente.strftime('%d/%m/%Y')} (ou backup das ultimas 24 h)")
        logging.info(f"  Data do backup mais recente: {grupo_recente.date.strftime('%d/%m/%Y')}")

        sucesso_validacao, status_validacao = Validator.validate_group_for_copy(grupo_recente, data_agente, is_huawei)
        
        if not sucesso_validacao:
            logging.warning(f"  Ação: Cópia ignorada. Motivo: {status_validacao.value}")
            return {"nome": nome_original, "status": status_validacao.value, "cameras": None}

        # Equipamento com "backup só quando pedido" no backup agendado (1.1.96): o completo já está guardado no
        # servidor; aqui só confere que a origem continua gerando backup (o status das câmeras segue normal).
        if equipamento.get("_somente_verificar"):
            data_txt = grupo_recente.date.strftime('%d/%m/%Y')
            logging.info(f"  Só verificação: backup de {data_txt} encontrado na origem "
                         f"({grupo_recente.total_size_mb:.0f} MB). O completo fica guardado no servidor.")
            return {"nome": nome_original, "status": BackupStatus.OK.value, "cameras": None,
                    "motivo": f"Só verificação: backup de {data_txt} na origem; o completo fica guardado no "
                              f"servidor e é refeito quando pedido no painel."}

        # 3. Verifica duplicidade (já foi copiado?)
        # O nome do arquivo destino deve conter a identificação do equipamento
        prefixo = "HIKCENTRAL_" if tipo_parser.upper() == "HIKCENTRAL" else "OLT_" + ("HUAWEI_" if is_huawei else "UNM2000_")
        arquivos_para_copiar = []
        ja_processado = True
        
        for f in grupo_recente.files:
            if is_huawei:
                # OLT_HUAWEI_<NOME>_<DATA>_CONFIGURATION.txt
                nome_destino = f"{prefixo}{nome_safe}_{grupo_recente.date.strftime('%Y%m%d_%H%M%S')}_{f.file_type}{f.path.suffix}"
            elif f.file_type == "DIGIFORT_DIR":
                nome_destino = f.path.name
            else:
                ext = f.path.suffix if (f.path.suffix or f.is_smb or f.is_sftp) else ""
                nome_destino = f"{prefixo}{nome_safe}_{grupo_recente.date.strftime('%Y%m%d_%H%M%S')}{ext}"
                
            caminho_destino = pasta_eq / nome_destino
            arquivos_para_copiar.append((f, caminho_destino))
            
            if somente_preparar or not caminho_destino.exists():
                ja_processado = False

        if ja_processado:
            logging.info(f"  Backup de {grupo_recente.date.strftime('%d/%m/%Y')} já existe e foi validado.")
            return {"nome": nome_original, "status": BackupStatus.JA_PROCESSADO.value, "cameras": None}

        # 4. Verifica Estabilidade (está sendo escrito?)
        if not Validator.is_stable(grupo_recente):
            logging.warning(f"  Ação: Cópia ignorada. Motivo: {BackupStatus.EM_PROCESSAMENTO.value}")
            return {"nome": nome_original, "status": BackupStatus.EM_PROCESSAMENTO.value, "cameras": None}

        if somente_preparar:
            return {
                "nome": nome_original,
                "status": "PRONTO",
                "arquivos_origem": [(origem, destino.name) for origem, destino in arquivos_para_copiar],
                "tamanho_mb": grupo_recente.total_size_mb,
                "cameras": None,
            }

        # 5. Cópia Segura
        logging.info(f"  Iniciando cópia segura ({grupo_recente.total_size_mb:.2f} MB total)")
        
        arquivos_copiados = []
        for origem, destino in arquivos_para_copiar:
            sucesso_copia, status_copia = self.copier.copy_file(origem, destino)
            nome_arq = origem.path.name if hasattr(origem, "path") else origem.name
            if not sucesso_copia:
                logging.error(f"  Falha ao copiar: {nome_arq}")
                return {"nome": nome_original, "status": status_copia.value, "cameras": None}
            arquivos_copiados.append(destino.name)

        status_cameras = None
        if (equipamento.get("tipo") or "").upper() == "DIGIFORT":
            status_cameras = self._status_cameras_digifort(equipamento, pasta_eq, conf, arquivos_copiados, capturar_imagens=False)

        logging.info(f"  Backup processado com sucesso. Arquivos: {', '.join(arquivos_copiados)}")

        return {
            "nome": nome_original,
            "status": BackupStatus.OK.value,
            "arquivos": arquivos_copiados,
            "destino": str(pasta_eq),
            "tamanho_mb": grupo_recente.total_size_mb,
            "cameras": status_cameras
        }

    def _status_cameras_digifort(self, equipamento: dict, pasta_eq: Path, conf: dict, arquivos_copiados: list,
                                 capturar_imagens: bool = True):
        """Status das cameras do Digifort: ping, tempo de gravacao (arquivos de indice) e, se `capturar_imagens`,
        imagem da noite via RTSP. Independe do backup da configuracao ter sido copiado agora: o chamador roda isto
        tambem quando o backup e antigo, ja foi processado ou nao foi encontrado. Retorna a lista ou None se falhou."""
        nome_original = equipamento.get("name", "Equipamento_Desconhecido")
        status_cameras = None
        logging.info("  [DIGIFORT] Buscando status de gravacoes e CSV localmente...")
        try:
            from src.application.webhook_digifort import get_detalhes_cameras, get_status_cameras, get_caminho_csv, ping_camera

            cfg_ext = equipamento.get("config_extra", {})
            caminho_export = cfg_ext.get("caminho_csv", "")
            caminho_log = cfg_ext.get("caminho_log_csv", "")

            cameras_servidor = equipamento.get("cameras_config") or []
            # Com a pasta de gravacoes configurada, as cameras e o status vem das pastas (sem export/CSV de quedas).
            # Vazio ({}: configurada mas ilegivel) ou None (nao configurada): segue pelo export/CSV, que usa este
            # mesmo resultado para o tempo de gravacao de cada camera.
            resumos_gravacao = _resumos_gravacao_digifort(cfg_ext.get("pasta_gravacoes", ""), cameras_servidor)
            if resumos_gravacao:
                status_cameras, cameras_para_captura = _cameras_pelas_pastas(
                    resumos_gravacao, cameras_servidor, ping_camera)
                sem_pasta = [c["nome"] for c in status_cameras if c["pasta_gravacao"] is None]
                if sem_pasta:
                    logging.warning(f"  [DIGIFORT] Camera(s) da Galeria sem pasta de gravacao: {', '.join(sem_pasta[:10])}")
                logging.info(f"  [DIGIFORT] {len(status_cameras)} camera(s) lidas das pastas de gravacao.")
                if capturar_imagens and cameras_para_captura and conf is not None:
                    _capturar_imagens_noite(nome_original, cameras_para_captura, conf, status_cameras)
                return status_cameras

            # Câmeras detectadas localmente (export_cameras.csv): canal 1..N, nome, ip, status.
            # Câmeras configuradas na Galeria do servidor: ip/usuário/senha/modelo por nome.
            status_dict = get_status_cameras(caminho_export, caminho_log)
            detalhes_locais = get_detalhes_cameras(caminho_export, caminho_log, status_dict=status_dict)
            por_nome_servidor = {(c.get("nome") or "").strip().lower(): c for c in cameras_servidor}
            por_ip_servidor = {}
            for c in cameras_servidor:
                ip_srv = (c.get("ip") or "").strip()
                if ip_srv:
                    por_ip_servidor.setdefault(ip_srv, []).append(c)

            pastas_usadas = set()

            status_cameras = []
            cameras_para_captura = []
            for det in detalhes_locais:
                canal = det["canal"]
                nome_cam = det["nome"]
                ip_local = (det.get("ip") or "").strip()
                cam_srv = por_nome_servidor.get((nome_cam or "").strip().lower())
                if not cam_srv and ip_local:
                    cams_ip = por_ip_servidor.get(ip_local) or []
                    if len(cams_ip) == 1:
                        cam_srv = cams_ip[0]
                ip_cam = ip_local or (cam_srv.get("ip") if cam_srv else "") or "N/A"
                is_ok = det["status"] == "OK"
                total_dias, mapa_str, dias_gravados, status_grav, pasta_grav = _gravacao_digifort(
                    nome_cam, is_ok, resumos_gravacao, pastas_usadas)
                status_cameras.append({
                    "canal": canal,
                    "nome": nome_cam,
                    "ip": ip_cam,
                    "online": is_ok,
                    "status_comunicacao": "ONLINE" if is_ok else "OFFLINE",
                    "status_gravacao": status_grav,
                    **({"pasta_gravacao": pasta_grav} if resumos_gravacao is not None else {}),
                    "total_dias": total_dias,
                    "mapa": mapa_str,
                    "dias_com_gravacao": dias_gravados,
                })
                if ip_cam and ip_cam != "N/A":
                    # O canal enviado ao servidor é o da Galeria
                    cameras_para_captura.append({
                        "canal": cam_srv["canal"] if cam_srv and cam_srv.get("canal") is not None else canal,
                        "nome": nome_cam,
                        "ip": ip_cam,
                        "username": (cam_srv or {}).get("username") or "admin",
                        "password": (cam_srv or {}).get("password") or "navarro@123",
                        "modelo": (cam_srv or {}).get("modelo") or "Hikvision",
                        "canal_rtsp": (cam_srv or {}).get("canal_rtsp"),
                        "ip_compartilhado": bool((cam_srv or {}).get("ip_compartilhado")),
                    })

            # Câmeras só configuradas no servidor (não detectadas no export local) também entram na captura e no status
            nomes_vistos = {(c.get("nome") or "").strip().lower() for c in cameras_para_captura}
            for cam_srv in cameras_servidor:
                nome_srv = cam_srv.get("nome") or ""
                nome_srv_lower = nome_srv.strip().lower()
                if nome_srv_lower not in nomes_vistos:
                    ip_srv = (cam_srv.get("ip") or "").strip()
                    if ip_srv:
                        cameras_para_captura.append(cam_srv)
                        
                    if nome_srv in status_dict:
                        st_val = status_dict[nome_srv]
                    elif nome_srv_lower in status_dict:
                        st_val = status_dict[nome_srv_lower]
                    elif ip_srv and ip_srv != "N/A":
                        is_ping_ok = ping_camera(ip_srv)
                        st_val = "OK" if is_ping_ok else "FALHA"
                    else:
                        st_val = "FALHA"

                    is_ok = (st_val == "OK")
                    total_dias, mapa_str, dias_gravados, status_grav, pasta_grav = _gravacao_digifort(
                        nome_srv, is_ok, resumos_gravacao, pastas_usadas)
                    status_cameras.append({
                        "canal": cam_srv.get("canal") or (len(status_cameras) + 1),
                        "nome": nome_srv,
                        "ip": ip_srv or "N/A",
                        "online": is_ok,
                        "status_comunicacao": "ONLINE" if is_ok else "OFFLINE",
                        "status_gravacao": status_grav,
                        **({"pasta_gravacao": pasta_grav} if resumos_gravacao is not None else {}),
                        "total_dias": total_dias,
                        "mapa": mapa_str,
                        "dias_com_gravacao": dias_gravados,
                    })

            if resumos_gravacao:
                sem_camera = sorted(set(resumos_gravacao) - pastas_usadas)
                if sem_camera:
                    logging.info(f"  [DIGIFORT] Pastas de gravacao sem camera com o mesmo nome na planilha: {', '.join(sem_camera)}")
                sem_pasta = [c["nome"] for c in status_cameras if c["status_gravacao"] == "NAO_VERIFICADO"]
                if sem_pasta:
                    amostra = ", ".join(str(n) for n in sem_pasta[:10]) + ("..." if len(sem_pasta) > 10 else "")
                    logging.warning(f"  [DIGIFORT] {len(sem_pasta)} camera(s) sem pasta de gravacao correspondente "
                                    f"(NAO_VERIFICADO): {amostra}")
            logging.info("  [DIGIFORT] Status das cameras obtido com sucesso.")

            if capturar_imagens and cameras_para_captura and conf is not None:
                _capturar_imagens_noite(nome_original, cameras_para_captura, conf, status_cameras)

            arquivo_log = get_caminho_csv(caminho_log)
            if not equipamento.get("_somente_verificar") and os.path.isfile(arquivo_log):
                caminho_csv = pasta_eq / "quedas_cameras.csv"
                shutil.copy2(arquivo_log, caminho_csv)
                arquivos_copiados.append("quedas_cameras.csv")
                logging.info("  [DIGIFORT] CSV adicionado ao backup.")
        except Exception as e:
            logging.warning(f"  [DIGIFORT] Falha ao processar status: {e}")
        return status_cameras

    def _get_parser(self, tipo_parser: str) -> BaseParser:
        if tipo_parser.upper() == "UNM2000":
            return UNM2000Parser()
        elif tipo_parser.upper() == "HUAWEI":
            return HuaweiParser()
        elif tipo_parser.upper() == "HIKCENTRAL":
            return HikCentralParser()
        return None
