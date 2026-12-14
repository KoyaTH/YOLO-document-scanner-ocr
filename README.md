# Scanner de documentos – Câmara

Transforma **fotos de documentos** em **PDF pesquisável** (dá para buscar palavras com Ctrl+F),
com OCR em português. Feito para digitalizar ofícios, atas, requerimentos etc.

Para cada foto ele:
1. acha a folha e endireita (corta a mesa e corrige a inclinação do celular);
2. limpa a imagem (tira sombras e o amarelado do papel);
3. vira a página sozinho se ela estiver de lado ou de ponta-cabeça;
4. gera o **PDF pesquisável** e um **.txt** com o texto;
5. anota tudo no **relatorio.csv** e marca **REVISAR** quando algo pode ter dado errado.

Baseado no [document-scanner-ocr](https://github.com/Nawaf-Rayhan585/YOLO_Projects/tree/main/document-scanner-ocr)
de Nawaf Rayhan (licença MIT), com OCR em português, PDF, lotes, correção de orientação e outras correções.

## Instalação (uma vez só)

Precisa de **Python 3.10+** instalado. Abra o PowerShell nesta pasta e rode:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar.ps1
```

Isso instala o Tesseract (motor de OCR), as bibliotecas Python e o idioma português.

## Como usar

**Cada foto vira um PDF** (fotos soltas numa pasta):
```powershell
python scanner.py C:\fotos --saida C:\digitalizados
```

**Documento com várias páginas** – junta todas as fotos da pasta num PDF só, na ordem dos nomes
(`pag1, pag2, ..., pag10` ficam na ordem certa):
```powershell
python scanner.py "C:\fotos\Ata 12-2026" --juntar --nome "Ata 12-2026"
```

**Vários documentos de uma vez** – crie uma subpasta por documento; cada subpasta vira um PDF
com o nome dela:
```
Lote dezembro\
  Ata nº 12\        -> Ata nº 12.pdf (3 páginas)
    pag1.jpg  pag2.jpg  pag3.jpg
  Ofício 127\       -> Ofício 127.pdf (2 páginas)
    IMG_0001.jpg  IMG_0002.jpg
```
```powershell
python scanner.py "C:\Lote dezembro" --por-pasta --saida C:\digitalizados
```

**Pela webcam** – ESPAÇO captura página, ENTER termina o documento, ESC cancela.
O contorno fica verde quando a folha foi encontrada:
```powershell
python scanner.py --webcam 0 --nome "Oficio 127-2026"
```

### Opções úteis
| Opção | Para que serve |
|---|---|
| `--modo pb` | Preto e branco: PDF menor (o padrão `cinza` tira sombras e lê melhor fotos reais) |
| `--modo cor` | Mantém as cores (carimbos e assinaturas coloridas, fotos) |
| `--idioma por+eng` | Documentos com trechos em inglês |
| `--conf-minima 80` | Fica mais exigente ao marcar REVISAR (padrão: 70) |
| `--sem-rotacao` | Não vira as páginas automaticamente |

## O que sai na pasta de saída
- `NOME.pdf` – o documento pesquisável (tamanho A4);
- `NOME.txt` – só o texto;
- `relatorio.csv` – abre no Excel: uma linha por página, com o status **ok** ou **REVISAR** e o motivo;
- `_paginas\` – as imagens já tratadas de cada página (pode apagar depois de conferir).

## Dicas para o estagiário tirar boas fotos
- **Fundo escuro** (mesa escura, pasta preta, cartolina) ajuda muito a achar a borda da folha.
- A folha **inteira** na foto, com um pouco de mesa aparecendo em volta.
- Boa luz, **sem flash** (o flash deixa um reflexo que apaga o texto) e sem sombra do celular em cima.
- Celular paralelo à folha e foto nítida (toque na tela para focar).
- Sempre confira no `relatorio.csv` as páginas marcadas **REVISAR** e refotografe se precisar.

## Licença

[MIT](LICENSE). Baseado no trabalho de Nawaf Rayhan, também sob licença MIT.

## Limitações
- Texto **manuscrito** não é bem reconhecido pelo OCR (a imagem fica no PDF, mas a busca não acha).
- Folhas muito amassadas ou dobradas não ficam totalmente retas.
- Testado com fotos simuladas: com fotos reais, faça um teste com alguns documentos antes de usar em lote grande.
- Se a Câmara tiver scanner de mesa ou multifuncional com alimentador, ele é mais rápido para grandes volumes.
  Use a opção de digitalizar para uma pasta e rode este programa em cima dela, ou use o NAPS2 (gratuito).
