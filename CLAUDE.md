# PixelForge — contexto do projeto

Ferramenta de linha de comando, com uma interface no navegador, que cria sprites
de jogo a partir de uma grade de caracteres: cada símbolo é uma cor, cada
posição é um pixel. O arquivo `.sprite` é texto puro, então dá para versionar no
git e corrigir um pixel na mão sem reprocessar a imagem inteira.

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
  sheet.py         # folha + atlas JSON + .tres do Godot, GIF
  gen.py           # gerador por IA, opcional e fora do projeto: ligar, pedir, baixar
  server.py        # interface: servidor local, JSON <-> Sprite, sem estado
  ui/              # a tela: app.js (tudo), create.js, anim.js, view.js (canvas), store.js
interface.bat      # dois cliques abrem a interface no Windows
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
python sprite.py trace desenho.png --smooth --cols 48        # imagem lisa
python sprite.py preview heroi.sprite      # mostra colorido no terminal
python sprite.py anim heroi.sprite parado  # escreve a @anim no arquivo
python sprite.py sheet heroi.sprite -o heroi.png        # + heroi.json e heroi.tres
python sprite.py ui                        # interface no navegador
python sprite.py baixar-ia                 # 9 GB em ../pixelforge-ia, para a aba Criar
python testes/teste.py                     # 257 verificações, sai 1 se falhar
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

**A grade não tem passo fixo: `cut_lines` encaixa cada linha na borda.** Em
imagem real de IA o bloco varia dentro do mesmo desenho (21 a 27px numa poção de
bloco 24), e a grade uniforme escorregava até cortar blocos ao meio. A FFT
continua dizendo o tamanho; uma programação dinâmica escolhe os cortes, pagando
por fugir dele e ganhando pela força da borda. Erro de reconstrução nas três
imagens reais testadas: 32 → 6, 16 → 8 e 33 → 13.

**Os dois eixos são medidos separados e reconciliados por razão harmônica.**
Se `max/min` fica perto de um inteiro (2x, 3x), a medida maior é um
sub-harmônico vindo da simetria do próprio desenho, e a menor é a confiável.
Sem isso, o slime dá 8 colunas em vez de 16 quando o bloco é pequeno.

**Se os eixos discordam fora dessa razão, quem desempata é `edge_gap`.** Uma coroa
quadrada saiu 58×44, esticada: 21,5 px num eixo e 30,3 no outro, quando o bloco
tinha 27. O bloco variava tanto que o pico da FFT se espalhou. A autocorrelação mede
a distância até a borda seguinte e não acumula esse desvio. Em 500 sintéticos
irregulares, os acertos foram de 365 para 430. Ela não é a medida principal: com
os eixos de acordo nada muda (no pato, ela diria 27 onde a FFT acerta 29,5). Bloco
retangular de verdade continua valendo se as duas medidas concordam em até 3%.

**Imagem lisa (`--smooth`) só é adivinhada quando não há bloco nenhum.** Bloco de
1 px numa grade acima de 256 vira imagem lisa, com aviso: antes a tela recusava, e
parecia que a imagem não abria. Num sprite em tamanho real, 1 px é a medida certa.
Fora disso quem decide é a pessoa, porque a FFT também devolve um tamanho qualquer
vindo do desenho (53 px numa ilustração cheia). `smooth=None` é "ninguém escolheu"
e `False` é "medir mesmo assim": sem os dois, desmarcar a caixa não teria efeito.

**Em imagem lisa a grade é reta.** O encaixe de `cut_lines` se agarrava aos contornos
e fugiu 2,7 células numa grade de 144×192, mesmo com `--cols` e `--rows` dados.

**Em imagem lisa, a franja sai pela mistura (`drop_halo`).** A grade corta o contorno
em qualquer ponto, e a beirada saía com pontos claros. A mistura cai na reta entre o
fundo e o desenho, e o lugar nela diz se o pixel é fundo ou contorno. A cor do desenho é
procurada nos vizinhos e dentro do próprio bloco: só com os vizinhos, sobravam 17
pontos num cavaleiro de contorno fino, e agora sobram 2. Não vale para imagem com blocos, que
já se encaixa nas bordas.

**Fundo sai por flood fill a partir da borda, não por "toda célula dessa
cor".** Senão um olho branco no meio do sprite vira buraco só porque o fundo
também é claro. A tolerância sai da variação do próprio fundo: o valor fixo (52)
apagava contorno escuro em fundo preto. Entre 5 e 14 de distância pode ser contorno
(a IA pintou (8, 0, 0) sobre (0, 0, 0)) ou quina misturada; decide quanto do miolo
tem a cor do fundo, somado no grupo de vizinhos. Só baixar o piso para 5 deixava
18 pontinhos pretos em volta do herói. Se a borda já é transparente, não há
flood, porque a cor escondida no transparente costuma ser preta.

**A redução de cores roda só no sprite, depois do recorte do fundo.** Antes ela
gastava duas entradas da paleta com variações do fundo.

**Sem paleta, o `trace` também agrupa por tom (`merge_tones`), não pelo corte
mediano do Pillow.** O corte mediano divide por quantidade de pixels: partia o
contorno em vários verdes e misturava cores pequenas. Em sprites sintéticos de
8 cores, os pixels com cor bem errada caem de 6,9% para 0,07%, e o slime volta com
4 cores em vez de 11. `--colors` virou teto de verdade: não inventa cor para
chegar no número. O padrão era 12 e agora é sem limite (até os símbolos da
`RAMP`): arte real tem de 11 a 24 tons, e cortar trocava rosa por laranja. O preço está em "Limites conhecidos".

**Cada bloco vira um pixel pela mediana do miolo (60% centrais)**, não pela
média do bloco inteiro — a borda está borrada e contamina a cor. Se o miolo tem
duas cores (a grade cortou o bloco), vale o lado maior: a mediana inventava uma
cor no meio. Contar a maioria na célula inteira, e não só no miolo, foi testado e
piora: a borda borrada entra na conta (pixels errados nos sintéticos: 2,6% → 3,6%).

**Os símbolos saem de uma rampa escuro→claro (`RAMP`).** Assim a grade no
arquivo de texto já lembra o desenho quando você abre o `.sprite`.

**`--palette` mapeia o tom, não o pixel, e não passa pelo corte
mediano.** Duas versões mais simples falharam na medição. Quantizar antes erra ~7% dos pixels,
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

**O `.tres` usa caminho relativo e leva uma marca em metadado.** Relativo porque
assim não é preciso achar o `project.godot`. A marca (`TRES_MARK`) diz que o
arquivo é do `sheet`: `.tres` é a extensão de qualquer recurso do Godot, e
`heroi.tres` pode ser outra coisa. É metadado, e não comentário, porque o editor
apaga comentário ao salvar. O `uid` do arquivo antigo é mantido, porque é por ele
que as cenas apontam. Conferido no Godot 4.8, inclusive depois de salvo por ele.

**Comando que pode apagar desenho não grava sozinho.** `mirror` e `pad`
mostram na tela e só gravam com `-o`. O `trace` e o `new` recusam um
`.sprite` que já existe, a não ser com `--force`: ali podem estar correções e
`@anim`. O `anim` grava no próprio arquivo porque
só acrescenta no fim, sem reescrever o resto.

**O que é salvo não perde o que foi escrito à mão:** cor sem uso, comentário
da paleta e da `@anim` sobrevivem ao `dumps`, e a quebra de linha é sempre LF.

**A interface não tem regra própria.** Ler, traçar, animar e salvar passam sempre
pelo Python: a tela manda o sprite em JSON e o servidor o relê do próprio
`dumps`, com as mesmas conferências de um arquivo aberto. Só pintar e trocar
cor acontecem no navegador, para não ter atraso. O servidor não guarda nada; os desenhos abertos
ficam no IndexedDB, que é separado por porta. Por isso, abrir de novo leva à
janela que já existe em vez de subir em outra porta.

**O servidor confere `Host` e uma chave por sessão.** Qualquer site aberto em
outra aba alcança o `127.0.0.1`, e a exportação grava arquivos.

**A IA é um programa de fora, e o projeto só conversa com ele por HTTP.** São 9 GB, só
NVIDIA, e a regra de duas dependências continua valendo. O servidor devolve só a
imagem: quem vira grade é o `trace` de sempre, então tudo o que a IA faz se ajusta como
qualquer imagem. O gerador fecha junto com o PixelForge (`tie`), porque o Windows
não fecha os filhos e um esquecido segura 6 GB da placa.

**O fundo pedido à IA é magenta, ou verde se o desenho é rosa.** Em fundo cinza, o vão
entre a vassoura e o corpo da bruxa ficava pintado. A cor passada ao `trace` é a
que saiu na imagem, porque a IA não acerta o tom.

**Os pedidos à IA foram medidos; mexer neles muda tudo.** "No shadow" faz a sombra
aparecer. "Pixel art sprite, X, game asset" desenha uma poção, e "game sprite of X"
desenha uma pedra. "Full body" conserta a guerreira que saía só de rosto e transforma a espada
de gelo numa pessoa, por isso existe o campo "O que é". Ao virar, repetir a
descrição é o que mantém o escudo na mão. Imagem de 256 px serve para grade até 64: em
imagem maior, o magenta vaza para a roupa. O ajuste (LoRA) de pixel art testado não mudou nada.

**Os campos de cabelo, roupa e cores viram uma frase no Python (`describe`).** Com pedido
curto, o modelo desenha mal: "mago" vira monge e "guerreira", um cavaleiro de capacete.
Com o mesmo pedido detalhado, Z-Image Turbo e klein base não ganharam dele. A frase inteira
fica guardada no desenho, porque é ela que se repete ao virar.

**Não há campo de contorno, de propósito.** A IA desenha preto mesmo com "no outline", e a
palavra apagou o rosto do gato. Feito depois, em cima da grade, também não serve: tirar o
contorno quebra cajado e lança, e trocar pela cor vizinha leva de 16 a até 26 cores.

**Virar usa o `.sprite` como modelo, não a imagem da IA.** Fica igual, e leva junto o que
foi corrigido à mão. A vista nova sai travada na paleta do modelo.

**"De lado" pede uma folha com duas vistas e fica com a da direita (`draw_side`).** Pedindo
só o perfil, a IA copiava o modelo ponto por ponto e virava só o rosto. Quem manda no lado do
olhar é a arma, não o pedido, e contra ela a espada some: a arma vai sempre para a esquerda
do modelo e o resultado é espelhado, então todos olham para a direita. O corte é no vão mais
perto do meio, porque desenho largo passa dele. "Holding the items" segura a lança no
lugar, mas deu uma arma ao ninja de mãos vazias: só entra se a descrição fala em item (`HOLDS`)
ou se não há descrição.

**Desenho aberto de arquivo pergunta o que é antes de virar.** Sem a descrição, a fada perdeu as
asas nas três tentativas.

**Interface em HTML, CSS e JS puros, sem framework nem etapa de build.** É a mesma
regra das dependências. O fundo é cinza neutro porque fundo colorido engana o
olho na hora de julgar a cor do sprite.

**O texto da tela tem acento, o do `.py` não.** As mensagens do Python também saem
no terminal; `sentence()`, em `store.js`, põe os acentos ao mostrar. Palavra nova
sem acento na tela entra na lista `ACCENTS`.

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

- Dois tons de propósito quase iguais (distância abaixo de `TONE`, como
  `#a08378` e `#92776d`) saem como um só, e `--colors` não separa. Nenhum par da
  PICO-8, Sweetie-16, DB16 ou DB32 chega tão perto. Sombra contínua sai em menos
  faixas (~7, eram 12). Baixar o `TONE` traz de volta o contorno em duas cores.
- Gradiente de iluminação a partir de uns ±15 níveis de um lado ao outro ainda
  parte uma cor em duas (o slime sai com 5; com ±40, sai com 8). Normalizar a
  iluminação antes de agrupar resolveria de verdade.
- Com blur perto de 1/4 do bloco, um pixel escuro isolado no meio do claro
  clareia na própria imagem e pode virar uma cor a mais (canto da boca do slime).
- Imagem em que partes do desenho têm blocos de largura diferente (o bico e os
  olhos do pato testado; a joia da coroa, meio bloco fora do resto) não cabe em
  grade reta nenhuma: sobra acerto à mão, ou tentar 1 coluna a mais ou a menos.
- Em imagem lisa, traço mais fino que meio pixel da grade some ou sai picado: a
  mediana escolhe a cor que ocupa mais área. Vale para contorno, olho e boca.
- Pixel da beirada com a cor do fundo (branco em fundo quase branco) sai junto.
- Blocos retangulares com um lado perto de 2x ou 3x o outro caem na regra de razão
  harmônica e saem errados. Caso raro; `--cols` e `--rows` resolvem na mão.
- Fundo que clareia ou escurece nas bordas alarga a tolerância, e aí um contorno
  quase da cor dele ainda some. O mesmo quando o desenho encosta na borda.
- Quando o sprite encosta nas quatro bordas da imagem, o flood fill não tem
  por onde entrar e o fundo fica. Não tratado.
- O modelo em uso não faz ciclo de animação: pedidos quatro quadros de andar, por texto e por
  esqueleto desenhado, saíram na mesma pose. O klein base com o ajuste
  `svntax-dev/pixel_spritesheet_4walk_small_lora_v1` faz, só em 32×32 e sem o que o
  personagem segura; testado e deixado de fora, porque são mais 4,4 GB.
- Sombra no chão ainda aparece às vezes e fica no sprite. De lado, o escudo pode sumir atrás
  do corpo.
- O gerador só foi testado no Windows com uma RTX 5060 de 8 GB.
- A interface não tem teste automático da tela no repositório, só do servidor: isso
  pediria um navegador controlado, que é dependência nova.

## Próximo passo

Animação sem IA: separar cabeça, braços e pernas de um sprite pronto e mover cada
parte com um esqueleto. O `trace` foi testado com quatro imagens reais de IA. Mais imagens ajudam a
calibrar `TONE`, `EDGE` e o custo do passo em `cut_lines`.

## Estilo

Código e comentários em português sem acentuação dentro do `.py` (o texto do
`--help` sai no terminal). Comentário explica **por que**, não o que a linha
faz. Era um arquivo só até passar de ~600 linhas; agora são módulos em
`pixelforge/`, e a mesma marca vale para cada um.
