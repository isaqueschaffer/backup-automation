"""Confere o build do Windows 7 (build.ps1 -Win7): nenhum binário pode importar função que só existe do Windows 8 em
diante, senão o executável não abre no Windows 7 ("ponto de entrada não encontrado" ou "procedimento não encontrado").

Uso: python checar_win7.py <pasta de trabalho do PyInstaller> <pasta dos executáveis>
Lê os .toc do PyInstaller para achar cada DLL/.pyd que entrou no executável e olha as importações (normais e
atrasadas) de cada um. Sai com código 1 e a lista se achar alguma.

Caso de 10/12/2026: cryptography >= 43 e bcrypt >= 4.1.3 (Rust) importam WaitOnAddress e ProcessPrng e derrubavam o
agente no Windows 7. Ficam de fora desta lista as funções que o Windows 7 ganha com as atualizações exigidas
(AddDllDirectory e afins: KB2533623/KB3063858) e as PathCch*, que vêm na api-ms-win-core-path-l1-1-0.dll do Python do
PythonVista, levada junto pelo PyInstaller.
"""
import ast
import glob
import os
import sys

import pefile

SO_WINDOWS_8 = {
    "GetSystemTimePreciseAsFileTime", "CreateFile2", "CopyFile2", "GetOverlappedResultEx", "WaitOnAddress",
    "WakeByAddressSingle", "WakeByAddressAll", "GetCurrentThreadStackLimits", "PrefetchVirtualMemory",
    "SetThreadInformation", "GetProcessInformation", "SetProcessInformation", "GetThreadDescription",
    "SetThreadDescription", "VirtualAlloc2", "MapViewOfFile3", "GetSystemCpuSetInformation", "DiscardVirtualMemory",
    "CreatePseudoConsole", "GetFileInformationByName", "QueryUnbiasedInterruptTimePrecise", "GetPackageFamilyName",
    "GetCurrentPackageId", "ProcessPrng", "GetFirmwareType", "GetSystemFirmwareTable", "GetIntegratedDisplaySize",
    "GetDpiForWindow", "GetDpiForSystem", "SetProcessDpiAwarenessContext", "GetDpiForMonitor",
    "GetSystemMetricsForDpi", "AdjustWindowRectExForDpi", "SetThreadDpiAwarenessContext", "GetProcessMitigationPolicy",
    "SetProcessMitigationPolicy", "GetAppContainerNamedObjectPath", "RoGetActivationFactory", "WindowsCreateString",
}
APLICATIVOS = ("TrilanAgentService", "TrilanAgentTray")


def binarios(pasta_trabalho, pasta_exes):
    """{caminho: nome} de cada DLL/.pyd dos .toc do PyInstaller, mais os próprios executáveis."""
    achados = {}

    def percorrer(item):
        if isinstance(item, (list, tuple)):
            if len(item) == 3 and all(isinstance(i, str) for i in item) and item[2] in ("BINARY", "EXTENSION"):
                achados[item[1]] = item[0]
            else:
                for filho in item:
                    percorrer(filho)

    for app in APLICATIVOS:
        for toc in glob.glob(os.path.join(pasta_trabalho, app, "*.toc")):
            try:
                with open(toc, encoding="utf-8") as f:
                    percorrer(ast.literal_eval(f.read()))
            except (OSError, ValueError, SyntaxError):
                continue
        achados[os.path.join(pasta_exes, app + ".exe")] = app + ".exe"
    return achados


def importacoes_do_windows_8(caminho):
    pe = pefile.PE(caminho, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                           pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
    for atributo in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
        for entrada in getattr(pe, atributo, []):
            nomes = sorted(i.name.decode() for i in entrada.imports if i.name and i.name.decode() in SO_WINDOWS_8)
            if nomes:
                yield entrada.dll.decode(), nomes


def main(pasta_trabalho, pasta_exes):
    lista = binarios(pasta_trabalho, pasta_exes)
    problemas = []
    for caminho, nome in sorted(lista.items(), key=lambda kv: kv[1]):
        for dll, nomes in importacoes_do_windows_8(caminho):
            problemas.append(f"{nome}: {dll} -> {', '.join(nomes)}")
    if problemas:
        print("Binários que não abrem no Windows 7:")
        print("\n".join(problemas))
        return 1
    print(f"OK: {len(lista)} binários sem funções exclusivas do Windows 8 em diante.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
