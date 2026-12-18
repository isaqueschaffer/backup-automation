"""Correções da revisão de 03/12/2026: Galeria com `imagem_noite` nula, ZIP do Cliente sem entradas repetidas
quando o pyzipper falha no meio, e busca do ZIP que não cai numa pasta sem permissão."""
import io
import zipfile
from pathlib import Path
from uuid import uuid4

from routers.equipamentos import _preencher_captura
from services import backup_runs, storage_service


def test_imagem_noite_nula_nao_derruba_a_galeria():
    obj = {"night_image_base64": "x"}
    _preencher_captura(obj, {"imagem_noite": None})
    assert obj["captura_status"] == "OK"
    obj = {"night_image_base64": None}
    _preencher_captura(obj, {"imagem_noite": {"status": "FALHA", "motivo": "x", "horario": "h"}})
    assert obj["captura_status"] == "FALHA"


def test_zip_do_cliente_sem_entradas_repetidas(tmp_path, monkeypatch):
    origem = tmp_path / "m.zip"
    with zipfile.ZipFile(origem, "w") as z:
        z.writestr("a.txt", "1")
        z.writestr("b.txt", "2")

    class _PyzipperQueFalhaNoMeio:
        def __init__(self, *a, **k):
            self._z = zipfile.ZipFile(origem)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._z.close()

        def setpassword(self, _):
            pass

        def namelist(self):
            nomes = self._z.namelist()
            for n in nomes:
                yield n
            raise RuntimeError("falhou depois de gravar")

        def read(self, n):
            return self._z.read(n)

    import pyzipper
    monkeypatch.setattr(pyzipper, "AESZipFile", _PyzipperQueFalhaNoMeio)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as zf_out:
        assert backup_runs.write_extracted_backup(zf_out, origem, "Maq", uuid4(), None, "m.zip", set())
    nomes = zipfile.ZipFile(io.BytesIO(saida.getvalue())).namelist()
    assert sorted(nomes) == ["Maq/a.txt", "Maq/b.txt"]


def test_busca_do_zip_ignora_pasta_sem_permissao(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_service.settings, "BACKUP_STORAGE_PATH", str(tmp_path))
    (tmp_path / "Cliente").mkdir()
    original = Path.iterdir

    def iterdir(self):
        if self.name == "Cliente":
            raise PermissionError("sem acesso")
        return original(self)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    assert storage_service.get_zip_path(uuid4(), "Maq", "backup_x.zip") is None
