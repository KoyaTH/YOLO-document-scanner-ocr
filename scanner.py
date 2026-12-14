"""
Scanner de documentos com OCR em português -> PDF pesquisável.

Baseado no document-scanner-ocr de Nawaf Rayhan (licença MIT):
https://github.com/Nawaf-Rayhan585/YOLO_Projects/tree/main/document-scanner-ocr

O que ele faz com cada foto:
  1. acha as 4 bordas da folha e endireita a perspectiva;
  2. limpa a imagem (preto e branco, cinza ou cor);
  3. corrige a orientação (folha de lado / de ponta-cabeça);
  4. gera PDF pesquisável + TXT com OCR em português;
  5. anota tudo em relatorio.csv, marcando o que precisa ser revisado.

Exemplos:
  python scanner.py foto.jpg
  python scanner.py fotos\\ --saida digitalizados
  python scanner.py fotos\\ata_12\\ --juntar --nome "Ata 12-2026"
  python scanner.py lote\\ --por-pasta            (cada subpasta vira um PDF)
  python scanner.py --webcam 0 --nome "Oficio 127-2026"
  python scanner.py --listar-cameras
"""

import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

AQUI = Path(__file__).resolve().parent
EXTENSOES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
A4_LADO_MAIOR_POL = 11.69  # polegadas


# ---------------------------------------------------------------- Tesseract

def achar_tesseract(caminho=None):
    candidatos = [caminho, shutil.which("tesseract"),
                  r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                  os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")]
    for c in candidatos:
        if c and Path(c).is_file():
            return str(c)
    sys.exit("ERRO: Tesseract não encontrado. Rode instalar.ps1 ou informe --tesseract CAMINHO.")


def achar_tessdata(tesseract, tessdata=None):
    candidatos = [tessdata, AQUI / "tessdata", Path(tesseract).parent / "tessdata"]
    for c in candidatos:
        if c and (Path(c) / "por.traineddata").is_file():
            return str(c)
    sys.exit("ERRO: idioma português (por.traineddata) não encontrado.\n"
             "Rode instalar.ps1, ou baixe por.traineddata e osd.traineddata em\n"
             "https://github.com/tesseract-ocr/tessdata_fast e coloque na pasta tessdata\\ ao lado deste script.")


def tessdata_sem_acento(tessdata):
    """No Windows o Tesseract não abre caminhos com acento (ex.: C:\\Users\\João, D:\\Câmara).
    Se for o caso, copia os arquivos de idioma para uma pasta só com caracteres simples."""
    tessdata = Path(tessdata).resolve()
    if str(tessdata).isascii():
        return str(tessdata)
    for base in (os.environ.get("PROGRAMDATA", r"C:\ProgramData"), tempfile.gettempdir(), "C:\\"):
        destino = Path(base) / "scanner-camara" / "tessdata"
        if not str(destino).isascii():
            continue
        try:
            destino.mkdir(parents=True, exist_ok=True)
            for arq in tessdata.iterdir():
                if arq.suffix in (".traineddata", ".ttf"):
                    alvo = destino / arq.name
                    if not alvo.is_file() or alvo.stat().st_size != arq.stat().st_size:
                        shutil.copy(arq, alvo)
            return str(destino)
        except OSError:
            continue
    sys.exit("ERRO: o caminho da pasta tessdata tem acento e não consegui copiá-la para outro lugar.\n"
             "Mova a pasta do scanner para um caminho sem acentos (ex.: C:\\scanner-camara).")


class OCR:
    """Chama o tesseract.exe. Ele sempre roda *dentro* da pasta de trabalho e recebe só nomes
    de arquivo simples (sem acento), porque no Windows ele não abre caminhos com acento."""

    def __init__(self, tesseract, tessdata, idioma):
        # o gerador de PDF do Tesseract precisa da fonte pdf.ttf dentro da pasta tessdata
        fonte = Path(tessdata) / "pdf.ttf"
        original = Path(tesseract).parent / "tessdata" / "pdf.ttf"
        if not fonte.is_file() and original.is_file():
            shutil.copy(original, fonte)
        self.exe, self.idioma = tesseract, idioma
        self.tessdata = tessdata_sem_acento(tessdata)
        self.tem_osd = (Path(self.tessdata) / "osd.traineddata").is_file()

    def _rodar(self, pasta, entrada, saida, *opcoes):
        # ordem exigida: entrada saída --tessdata-dir ... opções
        return subprocess.run([self.exe, entrada, saida, "--tessdata-dir", self.tessdata, *opcoes],
                              cwd=pasta, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def _pontuar(self, pasta, nome):
        """Soma da confiança das palavras reconhecidas: alta quando o texto está em pé."""
        r = self._rodar(pasta, nome, "stdout", "-l", self.idioma, "--psm", "3",
                        "-c", "tessedit_create_txt=0", "-c", "tessedit_create_tsv=1")
        total = 0.0
        for linha in r.stdout.splitlines()[1:]:
            partes = linha.split("\t")
            if len(partes) == 12:
                texto, conf = partes[11].strip(), float(partes[10] or -1)
                if conf > 0 and len(texto) >= 3 and any(c.isalpha() for c in texto):
                    total += conf
        return total

    def rotacao(self, pagina, pasta):
        """Graus (0/90/180/270) para girar no sentido horário e deixar o texto em pé.
        1) pela geometria, vê se as linhas de texto estão deitadas ou em pé;
        2) entre as 2 posições que deixam as linhas na horizontal, fica com a que o OCR lê melhor
           (texto de ponta-cabeça o OCR praticamente não lê).
        O detector automático do Tesseract (OSD) errou muito em fotos reais, por isso não é usado."""
        escala = min(1.0, 1600 / max(pagina.shape[:2]))
        pequena = cv2.resize(pagina, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        candidatos = (90, 270) if linhas_na_vertical(pequena) else (0, 180)
        notas = {}
        try:
            for giro in candidatos:
                # imencode + tofile: o cv2.imwrite falha calado em pastas com acento no Windows
                _, dados = cv2.imencode(".png", cv2.rotate(pequena, GIROS[giro]) if giro else pequena)
                dados.tofile(str(pasta / "_giro.png"))
                notas[giro] = self._pontuar(pasta, "_giro.png")
        finally:
            (pasta / "_giro.png").unlink(missing_ok=True)
        if max(notas.values()) == 0:  # sem texto legível (página em branco, foto ruim): não gira
            return 0
        return max(notas, key=notas.get)

    def gerar_pdf(self, imagens, base_saida):
        """Gera base_saida.pdf e .txt a partir das páginas (todas na mesma pasta).
        Devolve a confiança média do OCR de cada página."""
        pasta = imagens[0].parent
        (pasta / "lista.txt").write_text("\n".join(p.name for p in imagens) + "\n", encoding="ascii")
        r = self._rodar(pasta, "lista.txt", "ocr", "-l", self.idioma, "--psm", "3",
                        "-c", "tessedit_create_pdf=1", "-c", "tessedit_create_txt=1",
                        "-c", "tessedit_create_tsv=1")
        (pasta / "lista.txt").unlink(missing_ok=True)
        if r.returncode != 0 or not (pasta / "ocr.pdf").is_file():
            raise RuntimeError(f"Tesseract falhou: {r.stderr.strip()}")
        for ext in ("pdf", "txt"):
            os.replace(pasta / f"ocr.{ext}", f"{base_saida}.{ext}")
        return confianca_por_pagina(pasta / "ocr.tsv", len(imagens))


def confianca_por_pagina(tsv, n_paginas):
    somas, contagens = [0.0] * n_paginas, [0] * n_paginas
    with open(tsv, encoding="utf-8", errors="replace") as f:
        for linha in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            try:
                conf, pag = float(linha["conf"]), int(linha["page_num"]) - 1
            except (KeyError, TypeError, ValueError):
                continue
            if conf >= 0 and (linha.get("text") or "").strip() and 0 <= pag < n_paginas:
                somas[pag] += conf
                contagens[pag] += 1
    tsv.unlink(missing_ok=True)
    return [s / c if c else 0.0 for s, c in zip(somas, contagens)]


# ------------------------------------------------------- Visão computacional

def ordenar_cantos(pts):
    """Ordena 4 pontos em sentido horário começando no canto superior esquerdo.
    (Ordenar por ângulo nunca repete um canto, mesmo com a folha a 45°.)"""
    centro = pts.mean(axis=0)
    angulos = np.arctan2(pts[:, 1] - centro[1], pts[:, 0] - centro[0])
    pts = pts[np.argsort(angulos)]
    inicio = np.argmin(pts.sum(axis=1))
    return np.roll(pts, -inicio, axis=0).astype("float32")


def endireitar(imagem, cantos):
    tl, tr, br, bl = rect = ordenar_cantos(cantos)
    largura = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    altura = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    destino = np.array([[0, 0], [largura - 1, 0], [largura - 1, altura - 1], [0, altura - 1]], dtype="float32")
    matriz = cv2.getPerspectiveTransform(rect, destino)
    return cv2.warpPerspective(imagem, matriz, (largura, altura))


def mapas_de_borda(cinza):
    """Várias tentativas, da mais exigente para a mais sensível (ex.: folha branca em mesa clara)."""
    yield cv2.dilate(cv2.Canny(cinza, 60, 160), None, iterations=1)
    nucleo = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    yield cv2.morphologyEx(cv2.Canny(cinza, 15, 45), cv2.MORPH_CLOSE, nucleo, iterations=2)
    _, otsu = cv2.threshold(cinza, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    yield cv2.morphologyEx(otsu, cv2.MORPH_OPEN, nucleo, iterations=2)


def parece_borda_de_folha(cinza, quad):
    """Confere se o quadrilátero é mesmo a borda do papel, e não o bloco de texto ou outra coisa.
    Na borda real, logo *dentro* é papel (claro) e logo *fora* é a mesa (mais escura).
    No bloco de texto acontece o contrário: dentro tem letra (escuro), fora é margem branca."""
    mascara = np.zeros(cinza.shape, np.uint8)
    cv2.fillPoly(mascara, [quad.astype(np.int32)], 255)
    k = max(4, min(cinza.shape) // 40)
    nucleo = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * k + 1, 2 * k + 1))
    fora = cv2.dilate(mascara, nucleo) & ~mascara
    dentro = mascara & ~cv2.erode(mascara, nucleo)
    n_fora, n_dentro = np.count_nonzero(fora), np.count_nonzero(dentro)
    if n_dentro == 0 or n_fora < 0.3 * n_dentro:  # folha quase toda fora da foto: não dá p/ confirmar
        return False
    claro_dentro = cv2.mean(cinza, mask=dentro)[0]
    claro_fora = cv2.mean(cinza, mask=fora)[0]
    return claro_dentro - claro_fora >= 10


def angulos_razoaveis(quad, minimo=45, maximo=135):
    """Rejeita formas muito distorcidas (uma folha fotografada não vira uma 'cunha')."""
    for i in range(4):
        a, b, c = quad[i - 1], quad[i], quad[(i + 1) % 4]
        v1, v2 = a - b, c - b
        cos = np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9)
        if not minimo <= np.degrees(np.arccos(np.clip(cos, -1, 1))) <= maximo:
            return False
    return True


def achar_folha(imagem, area_minima=0.15):
    """Devolve os 4 cantos da folha (na escala da imagem original) ou None.
    None = não achou uma borda confiável; aí a foto é usada inteira (melhor que cortar texto)."""
    escala = 600.0 / imagem.shape[0]
    pequena = cv2.resize(imagem, (int(imagem.shape[1] * escala), 600))
    cinza = cv2.GaussianBlur(cv2.cvtColor(pequena, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    area_total = pequena.shape[0] * pequena.shape[1]

    for bordas in mapas_de_borda(cinza):
        contornos, _ = cv2.findContours(bordas, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(contornos, key=cv2.contourArea, reverse=True)[:10]:
            casco = cv2.convexHull(c)
            area = cv2.contourArea(casco)
            if not (area_minima * area_total <= area <= 0.98 * area_total):
                continue
            perimetro = cv2.arcLength(casco, True)
            for eps in (0.02, 0.03, 0.04, 0.05):
                aprox = cv2.approxPolyDP(casco, eps * perimetro, True)
                if len(aprox) == 4 and cv2.contourArea(aprox) >= 0.85 * area:
                    quad = ordenar_cantos(aprox.reshape(4, 2).astype("float32"))
                    if angulos_razoaveis(quad) and parece_borda_de_folha(cinza, quad):
                        return quad / escala
                    break
    return None


def limpar(imagem, modo):
    if modo == "cor":
        return imagem
    cinza = cv2.cvtColor(imagem, cv2.COLOR_BGR2GRAY)
    if modo == "cinza":
        # realça o contraste e depois divide pela iluminação de fundo: tira sombras e o
        # amarelado do papel sem "quebrar" letras finas (foi o que leu melhor em fotos reais)
        cinza = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(cinza)
        fundo = cv2.GaussianBlur(cinza, (0, 0), max(cinza.shape) / 40)
        return cv2.divide(cinza, fundo, scale=235)
    bloco = max(25, (min(cinza.shape) // 60) | 1)  # cresce com a resolução, sempre ímpar
    return cv2.adaptiveThreshold(cinza, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, bloco, 15)


GIROS = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def linhas_na_vertical(pagina):
    """True se as linhas de texto estão em pé (página de lado).
    Linhas horizontais fazem a soma de tinta por *linha* da imagem oscilar muito
    (linha de texto / espaço / linha de texto...), e a soma por *coluna* oscilar pouco."""
    cinza = pagina if pagina.ndim == 2 else cv2.cvtColor(pagina, cv2.COLOR_BGR2GRAY)
    escala = 800 / max(cinza.shape)
    cinza = cv2.resize(cinza, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    _, tinta = cv2.threshold(cinza, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    h, w = tinta.shape
    miolo = tinta[h // 10: -h // 10, w // 10: -w // 10].astype(np.float32)  # ignora bordas/mesa

    def oscilacao(perfil):
        return perfil.std() / (perfil.mean() + 1e-6)

    return oscilacao(miolo.sum(axis=0)) > oscilacao(miolo.sum(axis=1))


def salvar_pagina(imagem, caminho):
    """Salva com DPI calculado para o lado maior equivaler a uma folha A4 (PDF sai em tamanho real).
    Preto e branco vai em PNG; cinza/cor em JPG (o PDF fica ~20x menor)."""
    dpi = max(72, round(max(imagem.shape[:2]) / A4_LADO_MAIOR_POL))
    rgb = imagem if imagem.ndim == 2 else cv2.cvtColor(imagem, cv2.COLOR_BGR2RGB)
    extra = {"quality": 85} if caminho.suffix == ".jpg" else {}
    Image.fromarray(rgb).save(caminho, dpi=(dpi, dpi), **extra)


def processar_pagina(imagem, destino_png, args, ocr):
    cantos = achar_folha(imagem)
    pagina = endireitar(imagem, cantos) if cantos is not None else imagem
    maximo = int(400 * A4_LADO_MAIOR_POL)  # até 400 dpi numa A4 (celulares de 50 MP pesariam demais)
    if max(pagina.shape[:2]) > maximo:
        f = maximo / max(pagina.shape[:2])
        pagina = cv2.resize(pagina, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    pagina = limpar(pagina, args.modo)
    giro = 0
    if not args.sem_rotacao:
        giro = ocr.rotacao(pagina, destino_png.parent)
        if giro in GIROS:
            pagina = cv2.rotate(pagina, GIROS[giro])
    salvar_pagina(pagina, destino_png)
    return {"borda": cantos is not None, "giro": giro}


# ------------------------------------------------------------- Orquestração

def ordem_natural(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def imagens_da_pasta(pasta):
    return sorted((p for p in pasta.iterdir() if p.suffix.lower() in EXTENSOES), key=ordem_natural)


def nome_seguro(nome):
    return re.sub(r'[<>:"/\\|?*]+', "_", nome).strip() or "documento"


def ler_imagem(caminho):
    dados = np.fromfile(str(caminho), dtype=np.uint8)  # funciona com acentos no caminho (Windows)
    return cv2.imdecode(dados, cv2.IMREAD_COLOR)


def montar_documento(nome, fontes, args, ocr, relatorio):
    """fontes: lista de (rótulo, imagem BGR). Gera um PDF com todas as páginas."""
    nome = nome_seguro(nome)
    pasta_paginas = Path(args.saida) / "_paginas" / nome
    pasta_paginas.mkdir(parents=True, exist_ok=True)
    pngs, infos = [], []
    for i, (rotulo, imagem) in enumerate(fontes, 1):
        png = pasta_paginas / f"pagina_{i:03d}.{'png' if args.modo == 'pb' else 'jpg'}"
        infos.append(processar_pagina(imagem, png, args, ocr))
        pngs.append(png)
    base = Path(args.saida) / nome
    confs = ocr.gerar_pdf(pngs, base)
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    revisar = 0
    for (rotulo, _), info, conf in zip(fontes, infos, confs):
        motivos = []
        if not info["borda"]:
            motivos.append("borda da folha não encontrada")
        if conf < args.conf_minima:
            motivos.append(f"OCR com confiança baixa ({conf:.0f}%)")
        revisar += bool(motivos)
        relatorio.writerow([agora, f"{nome}.pdf", rotulo, "sim" if info["borda"] else "não",
                            info["giro"], f"{conf:.0f}", "REVISAR: " + "; ".join(motivos) if motivos else "ok"])
    aviso = f"  <- {revisar} página(s) para revisar" if revisar else ""
    print(f"[ok] {base}.pdf  ({len(fontes)} pág., confiança média {np.mean(confs):.0f}%){aviso}")


BACKENDS = [("MSMF", cv2.CAP_MSMF), ("DSHOW", cv2.CAP_DSHOW)]


def abrir_camera(fonte, largura=1920, altura=1080):
    """fonte: índice ('0', '1'...) ou endereço de um app Wi-Fi (http://IP:PORTA/video).
    Pede Full HD: sem isso o OpenCV costuma abrir em 640x480 e o OCR piora muito."""
    if not str(fonte).isdigit():
        cap = cv2.VideoCapture(str(fonte))
        return cap if cap.isOpened() else None
    for _, api in BACKENDS:  # câmeras virtuais (DroidCam, OBS) às vezes só aparecem num deles
        cap = cv2.VideoCapture(int(fonte), api)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, largura)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, altura)
            if cap.read()[0]:
                return cap
        cap.release()
    return None


def listar_cameras(maximo=6):
    achou = False
    for i in range(maximo):
        for nome, api in BACKENDS:
            cap = cv2.VideoCapture(i, api)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                ok, q = cap.read()
                cap.release()
                if ok:
                    sinal = "SEM IMAGEM (tela preta)" if q.mean() < 8 else "com imagem"
                    print(f"  --webcam {i}   {q.shape[1]}x{q.shape[0]}   {sinal}   [{nome}]")
                    achou = True
                    break
            cap.release()
    if not achou:
        print("  nenhuma câmera encontrada")


def capturar_webcam(fonte):
    cap = abrir_camera(fonte)
    if cap is None:
        print(f"ERRO: não consegui abrir a câmera {fonte}. Câmeras encontradas:")
        listar_cameras()
        sys.exit(1)
    larg, alt = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"Câmera aberta em {larg}x{alt}.")
    if alt and alt < 720:
        print("  [aviso] resolução baixa: o OCR vai sair pior. Aumente a resolução no app do celular.")
    paginas = []
    print("ESPAÇO = capturar página | ENTER = terminar documento | ESC = cancelar")
    while True:
        ok, quadro = cap.read()
        if not ok:
            break
        sem_sinal = quadro.mean() < 8
        cantos = None if sem_sinal else achar_folha(quadro)
        escala = min(1.0, 900 / quadro.shape[0])  # janela cabe na tela
        vista = cv2.resize(quadro, None, fx=escala, fy=escala) if escala < 1 else quadro.copy()
        if cantos is not None:
            cv2.polylines(vista, [(cantos * escala).astype(np.int32)], True, (0, 255, 0), 3)
        if sem_sinal:
            status = "SEM IMAGEM - abra o app DroidCam no celular / clique Start no DroidCam Client"
        else:
            status = f"Paginas: {len(paginas)}  |  " + ("folha OK" if cantos is not None else "procurando folha...")
        cv2.putText(vista, status, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        cv2.imshow("Scanner - ESPACO captura, ENTER termina", vista)
        tecla = cv2.waitKey(1) & 0xFF
        if tecla == 32:
            paginas.append((f"webcam pág. {len(paginas) + 1}", quadro.copy()))
            print(f"  página {len(paginas)} capturada")
        elif tecla in (13, 10):
            break
        elif tecla == 27:
            paginas = []
            break
    cap.release()
    cv2.destroyAllWindows()
    return paginas


def argumentos():
    p = argparse.ArgumentParser(description="Digitaliza fotos de documentos em PDF pesquisável (OCR em português).")
    p.add_argument("entradas", nargs="*", help="Fotos e/ou pastas com fotos")
    p.add_argument("--saida", default="digitalizados", help="Pasta de saída (padrão: digitalizados)")
    p.add_argument("--juntar", action="store_true", help="Junta todas as fotos num único PDF (em ordem de nome)")
    p.add_argument("--por-pasta", action="store_true", help="Cada subpasta da entrada vira um PDF com várias páginas")
    p.add_argument("--nome", help="Nome do PDF ao usar --juntar ou --webcam")
    p.add_argument("--webcam", help="Capturar pela câmera: índice (ex.: 0) ou endereço de app Wi-Fi (http://IP:PORTA/video)")
    p.add_argument("--listar-cameras", action="store_true", help="Mostra as câmeras disponíveis e sai")
    p.add_argument("--modo", choices=["cinza", "pb", "cor"], default="cinza",
                   help="cinza = padrão (tira sombras, lê melhor fotos reais); pb = preto e branco (PDF menor); cor = colorido")
    p.add_argument("--idioma", default="por", help="Idioma(s) do OCR, ex.: por ou por+eng (padrão: por)")
    p.add_argument("--sem-rotacao", action="store_true", help="Não corrigir orientação automaticamente")
    p.add_argument("--conf-minima", type=float, default=70, help="Confiança do OCR abaixo da qual marca REVISAR (padrão: 70)")
    p.add_argument("--tesseract", help="Caminho do tesseract.exe, se não for achado sozinho")
    p.add_argument("--tessdata", help="Pasta com por.traineddata e osd.traineddata")
    a = p.parse_args()
    if a.listar_cameras:
        print("Câmeras disponíveis:")
        listar_cameras()
        sys.exit(0)
    if not a.entradas and a.webcam is None:
        p.error("informe fotos/pastas ou use --webcam")
    return a


def main():
    args = argumentos()
    exe = achar_tesseract(args.tesseract)
    ocr = OCR(exe, achar_tessdata(exe, args.tessdata), args.idioma)
    Path(args.saida).mkdir(parents=True, exist_ok=True)

    caminho_rel = Path(args.saida) / "relatorio.csv"
    novo = not caminho_rel.exists()
    with open(caminho_rel, "a", newline="", encoding="utf-8-sig") as f:
        relatorio = csv.writer(f, delimiter=";")
        if novo:
            relatorio.writerow(["data_hora", "documento", "origem", "borda_encontrada", "giro_graus", "confianca_ocr", "status"])

        if args.webcam is not None:
            paginas = capturar_webcam(args.webcam)
            if paginas:
                montar_documento(args.nome or datetime.now().strftime("webcam_%Y-%m-%d_%H-%M-%S"), paginas, args, ocr, relatorio)
            return

        # monta a lista de documentos: [(nome, [arquivos])]
        documentos, arquivos_soltos = [], []
        for entrada in map(Path, args.entradas):
            if entrada.is_dir() and args.por_pasta:
                for sub in sorted((d for d in entrada.iterdir() if d.is_dir()), key=ordem_natural):
                    if imagens_da_pasta(sub):
                        documentos.append((sub.name, imagens_da_pasta(sub)))
                arquivos_soltos += imagens_da_pasta(entrada)
            elif entrada.is_dir():
                arquivos_soltos += imagens_da_pasta(entrada)
            elif entrada.is_file():
                arquivos_soltos.append(entrada)
            else:
                print(f"[aviso] não encontrado: {entrada}")
        if arquivos_soltos:
            if args.juntar:
                documentos.append((args.nome or arquivos_soltos[0].parent.name, arquivos_soltos))
            else:
                documentos += [(a.stem, [a]) for a in arquivos_soltos]
        if not documentos:
            sys.exit("Nenhuma imagem encontrada.")

        for nome, arquivos in documentos:
            fontes = []
            for a in arquivos:
                img = ler_imagem(a)
                if img is None:
                    print(f"[aviso] não consegui ler a imagem: {a}")
                    continue
                fontes.append((a.name, img))
            if fontes:
                try:
                    montar_documento(nome, fontes, args, ocr, relatorio)
                except RuntimeError as e:
                    print(f"[erro] {nome}: {e}")
            f.flush()

    print(f"\nRelatório: {caminho_rel}")


if __name__ == "__main__":
    main()
