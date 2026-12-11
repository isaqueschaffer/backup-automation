"""Descoberta das câmeras de NVR (câmeras IP, InputProxy) e DVR (canais analógicos) Hikvision pelo ISAPI.
Retorno: {canal_id: {"nome", "ip", "online"}} ou None se o equipamento não respondeu."""
from src.utils.xml_parser import parse_xml_seguro, detectar_namespace, texto
from src.utils.http import fazer_get


def _prefixo(ns):
    """(prefixo das tags, mapa de namespace) para find/findall: XML com namespace usa "hik:"."""
    return ("hik:", {"hik": ns}) if ns else ("", None)


def buscar_cameras_nvr(nvr_ip, usuario, senha):
    url_config = f"http://{nvr_ip}/ISAPI/ContentMgmt/InputProxy/channels"
    url_status = f"http://{nvr_ip}/ISAPI/ContentMgmt/InputProxy/channels/status"
    try:
        resp_config = fazer_get(url_config, usuario, senha)
        if resp_config.status_code != 200:
            return None

        root = parse_xml_seguro(resp_config.content)
        ns = detectar_namespace(root)
        p, ns_map = _prefixo(ns)
        elementos = root.findall(f"{p}InputProxyChannel", ns_map)
        if not elementos:
            return None

        cameras = {}
        for canal in elementos:
            source = canal.find(f"{p}sourceInputPortDescriptor", ns_map)
            ip = texto(source, f"{p}ipAddress", ns) if source is not None else ""
            cameras[texto(canal, f"{p}id", ns)] = {"nome": texto(canal, f"{p}name", ns), "ip": ip, "online": None}

        try:
            resp_status = fazer_get(url_status, usuario, senha)
            if resp_status.status_code == 200:
                root_status = parse_xml_seguro(resp_status.content)
                ns_status = detectar_namespace(root_status)
                ps, ns_map_status = _prefixo(ns_status)
                for st in root_status.findall(f"{ps}InputProxyChannelStatus", ns_map_status):
                    cid = texto(st, f"{ps}id", ns_status)
                    if cid in cameras:
                        cameras[cid]["online"] = texto(st, f"{ps}online", ns_status).lower() == "true"
        except Exception:
            pass  # sem o status, as câmeras ficam com online None (a gravação decide)

        return cameras
    except Exception:
        return None


def buscar_cameras_dvr(nvr_ip, usuario, senha):
    url = f"http://{nvr_ip}/ISAPI/System/Video/inputs/channels"
    try:
        resp = fazer_get(url, usuario, senha)
        if resp.status_code != 200:
            return None

        root = parse_xml_seguro(resp.content)
        ns = detectar_namespace(root)
        p, ns_map = _prefixo(ns)
        elementos = root.findall(f"{p}VideoInputChannel", ns_map)
        if not elementos:
            return None

        cameras = {}
        for canal in elementos:
            res_desc = texto(canal, f"{p}resDesc", ns)
            online = res_desc.upper() != "NO VIDEO" if res_desc else True
            cameras[texto(canal, f"{p}id", ns)] = {"nome": texto(canal, f"{p}name", ns), "ip": nvr_ip, "online": online}

        return cameras
    except Exception:
        return None
