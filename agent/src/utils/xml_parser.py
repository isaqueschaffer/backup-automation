"""Leitura tolerante dos XML dos equipamentos (ISAPI da Hikvision, NVMS da Motorola)."""
import re
import xml.etree.ElementTree as ET

# Caracteres que o XML 1.0 não aceita (controle, exceto tab/quebra de linha, e os fora da faixa válida)
_INVALIDOS_XML = re.compile("[^\x09\x0A\x0D\x20-퟿-�\U00010000-\U0010FFFF]")


def detectar_namespace(root):
    """Namespace do elemento raiz ('{ns}tag' -> 'ns'), ou None."""
    match = re.match(r"\{(.*?)\}", root.tag)
    return match.group(1) if match else None


def texto(elemento, caminho, namespace):
    """Texto (sem espaços nas pontas) do filho em `caminho`, com o prefixo 'hik' para o namespace; '' se não há."""
    if elemento is None:
        return ""
    el = elemento.find(caminho, {"hik": namespace}) if namespace else elemento.find(caminho)
    if el is not None and el.text:
        return el.text.strip()
    return ""


def limpar_xml(content_bytes):
    """Decodifica como UTF-8 e tira os caracteres que o XML não aceita (alguns NVR os mandam)."""
    return _INVALIDOS_XML.sub("", content_bytes.decode("utf-8", errors="replace"))


def parse_xml_seguro(content_bytes):
    """ET.fromstring; se o XML vier com caracteres inválidos, tenta de novo depois de limpá-lo."""
    try:
        return ET.fromstring(content_bytes)
    except ET.ParseError:
        return ET.fromstring(limpar_xml(content_bytes))
