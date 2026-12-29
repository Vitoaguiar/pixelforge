# PixelForge — contexto do projeto

Ferramenta de linha de comando que cria sprites de jogo a partir de uma grade
de caracteres: cada símbolo é uma cor, cada posição é um pixel. O arquivo
`.sprite` é texto puro, então dá para versionar no git e corrigir um pixel na
mão sem reprocessar a imagem inteira.

O objetivo que move o projeto: **gerar uma vez e depois corrigir um detalhe
sem gerar tudo de novo.** Qualquer mudança que torne o `.sprite` menos
editável à mão está indo contra o projeto.

## Estrutura

```
sprite.py          # só a linha de comando; reexporta as funções para scripts
pixelforge/
  colors.py        # cor em texto, rampas de símbolos
  model.py         # Sprite: ler, salvar, render, pad, quadros
  anim.py          # @anim: deslocamento da grade e animações prontas
  palette.py       # --palette: ler .gpl/.hex/.sprite, OKLab, tons
  trace.py         # PNG -> grade
  sheet.py         # folha + atlas JSON, GIF
testes/teste.py    # testes de regressão, sem framework. python testes/teste.py
exemplos/          # slime.sprite escrito à mão + saídas da demonstração
```

Dependências: `pillow` e `numpy`, nada além disso. Manter assim.

## Como rodar

```bash
python sprite.py new 16 16 -o heroi.sprite
python sprite.py render heroi.sprite -s 12 --outline "#000000"
python sprite.py trace ia.png --colors 8 --bg auto
python sprite.py trace ia.png --bg auto --palette jogo.gpl   # ou .hex, .sprite
python sprite.py preview heroi.sprite      # mostra colorido no terminal
python sprite.py anim heroi.sprite parado  # escreve a @anim no arquivo
python sprite.py sheet heroi.sprite -o heroi.png        # + heroi.json
python testes/teste.py                     # 104 verificações, sai 1 se falhar
```

## Decisões já tomadas (e por quê)

**`detect_cell_size` usa FFT, não heurística de contagem de bordas.** A
primeira versão procurava "qual período tem mais bordas" com um pente e
desempate para o período maior; ela detectou bloco de 64px numa imagem de
blocos de 13,9px. A versão atual soma o gradiente num eixo e olha o espectro:
as bordas dos blocos formam um pente de picos, com energia na frequência
fundamental `1/bloco` e nos harmônicos, **nunca abaixo dela**, então pegamos a
*menor frequência forte* (≥80% do pico). Interpolação parabólica dá resolução
abaixo do bin, por isso o detector acerta bloco de 13,8px e não arredonda para
14. Se for mexer aqui, rode `testes/teste.py` antes e depois: são 16 casos de
bloco × blur × reescala torta.

**Os dois eixos são medidos separados e reconciliados por razão harmônica.**
Se `max/min` fica perto de um inteiro (2x, 3x), a medida maior é um
sub-harmônico vindo da simetria do próprio desenho, e a menor é a confiável.
Sem isso, o slime dá 8 colunas em vez de 16 quando o bloco é pequeno.

**Fundo sai por flood fill a partir da borda, não por "toda célula dessa
cor".** Senão um olho branco no meio do sprite vira buraco só porque o fundo
também é claro.

**A quantização roda só no sprite, depois do recorte do fundo.** Antes ela
gastava duas entradas da paleta com variações do fundo.

**Cada bloco vira um pixel pela mediana do miolo (60% centrais)**, não pela
média do bloco inteiro — a borda está borrada e contamina a cor.

**Os símbolos saem de uma rampa escuro→claro (`RAMP`).** Assim a grade no
arquivo de texto já lembra o desenho quando você abre o `.sprite`.

**`--palette` mapeia o tom, não o pixel, e não passa pelo `quantize`.** Duas
versões mais simples falharam na medição. Quantizar antes erra ~7% dos pixels,
porque o corte mediano mistura cores antes de a paleta entrar. Mapear pixel a
pixel mancha: uma cor sólida que cai na fronteira entre duas entradas da
paleta sai meio de uma, meio de outra (o contorno do slime saía em três cores
na DB16). `find_tones` agrupa primeiro e o tom inteiro vai para uma cor só.

**A distância é OKLab com a croma × 1,5.** No OKLab puro o verde do slime vira
amarelo na DB16; com peso 2, o contorno escuro pode virar cinza médio.

**Dois tons na mesma cor da paleta ficam em dois símbolos.** Parece repetição
na `@palette`, mas é de propósito: dá para devolver a sombra trocando uma
linha. Só vale quando há borda nítida entre eles (`EDGE`), e `--colors` limita
o total de símbolos.

**Com paleta travada, o símbolo pertence à paleta.** O mesmo caractere é a
mesma cor em todos os sprites; só o símbolo extra de uma colisão varia. Mudar
o `.gpl` redistribui os símbolos dos próximos traces; usar um `.sprite` como
paleta mantém os que já estão lá.

**O quadro de animação é um deslocamento, não outra grade.** Com grades
separadas, corrigir um pixel seria corrigir N vezes. O preço é que pose que
muda de verdade (braço erguido, boca aberta) não cabe em `@anim`.

**Quem se move leva os próprios pixels; o buraco depende da emenda.** Em
`slide`: do lado em que a região estava presa ao desenho, a linha da emenda se
repete (estica); do lado solto, fica vazio. Faixa de ponta a ponta substitui a
linha onde chega (achata); caixa menor passa por cima, senão o vazio em volta
dela abriria um buraco no corpo.

**A folha tem células iguais e uma animação por linha, sem empacotar.** Assim
dá para cortar por grade fixa em qualquer motor. O `.json` junta dois formatos:
`cell`/`animations` é o da skill `animar-sprites` (o `check_anim.py` e o
`godot_frames.py` dela leem direto) e `frames`/`meta` é o atlas comum.

**Comando que pode apagar desenho não grava sozinho.** `mirror` e `pad`
mostram na tela e só gravam com `-o`. O `anim` grava no próprio arquivo porque
só acrescenta no fim, sem reescrever o resto.

**O que é salvo não perde o que foi escrito à mão:** cor sem uso, comentário
da paleta e da `@anim` sobrevivem ao `dumps`, e a quebra de linha é sempre LF.

## Armadilha do parser

`@` é ao mesmo tempo prefixo de seção (`@palette`, `@grid`) **e** um símbolo
de cor válido e muito usado (é o primeiro da rampa, costuma ser o contorno
escuro). Uma linha só vira cabeçalho de seção quando a palavra depois do `@`
está em `SECTIONS`. Já quebrou uma vez; tem teste cobrindo.

Na paleta, o **primeiro caractere da linha** é o símbolo e o resto é a cor —
não dá para dividir a linha por espaço em branco. `;` abre comentário no fim
da linha, e por isso não pode entrar na `RAMP` nem na `RAMP_LONG`: já esteve, e
o sprite era salvo mas não abria mais.

## Limites conhecidos

- Gradiente de iluminação na imagem de origem faz uma cor sólida virar duas
  entradas da paleta (o contorno do slime vira `#122e1d` de um lado e
  `#183524` do outro). Contorno hoje: subir `--colors` ou travar a paleta com
  `--palette`, que agrupa os dois tons. Normalizar a
  iluminação antes da quantização resolveria de verdade.
- Blocos retangulares (largura ≠ altura) caem na regra de razão harmônica e
  saem errados. Caso raro; `--cols` e `--rows` resolvem na mão.
- Quando o sprite encosta nas quatro bordas da imagem, o flood fill não tem
  por onde entrar e o fundo fica. Não tratado.

## Próximo passo

A lista combinada (paleta, folha, simetria, animação) acabou. Em aberto,
esperando decisão: usar `find_tones` também no `trace` sem paleta. Em sprites
sintéticos de 8 cores, os pixels com cor bem errada caem de 6,9% (quantização
em 12) para 0,07%, e o contorno do slime sai numa cor só. Muda a saída padrão
do comando, por isso não foi feito sem perguntar.

## Estilo

Código e comentários em português sem acentuação dentro do `.py` (o texto do
`--help` sai no terminal). Comentário explica **por que**, não o que a linha
faz. Era um arquivo só até passar de ~600 linhas; agora são módulos em
`pixelforge/`, e a mesma marca vale para cada um.
