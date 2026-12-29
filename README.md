# PixelForge

Sprites de jogo a partir de uma grade de caracteres. Cada símbolo é uma cor,
cada posição é um pixel. O arquivo `.sprite` é texto puro — dá para versionar
no git, abrir em qualquer editor e corrigir um pixel na mão.

```
@name  slime
@palette
.  none
@  #14301f
o  #4ade80
:  #bbf7d0
@grid
......@@@@......
....@@::oo@@....
...@@::oooo@@...
```

## Instalação

```bash
pip install pillow numpy
```

## A interface

```bash
python sprite.py ui
```

Ou dois cliques em `interface.bat`, no Windows. Abre no navegador, roda só no seu
computador e não instala nada além do que já está acima.

![A imagem da IA com a grade encontrada, ao lado do resultado](exemplos/interface.png)

1. **Criar**: descreva e a IA desenha. É opcional e pede uma instalação à parte;
   veja [Criar com IA](#criar-com-ia).
2. **Imagem**: solte ou cole a imagem da IA. À esquerda fica o original com as
   linhas onde a grade cortou; à direita, o resultado. Mudar um ajuste refaz na
   hora, e **Fixar para comparar** marca em rosa os pixels que mudaram.
3. **Editar**: lápis, borracha, balde, conta-gotas, simetria e troca de cores. Em
   **Texto** está o próprio arquivo `.sprite`.
4. **Animar**: comece por uma animação pronta, ou arraste sobre uma parte do
   desenho e mova com as setas. Cada quadro mostra a linha que vai para o arquivo.
5. **Exportar**: `.sprite`, PNG, GIF ou a folha para o Godot, direto na pasta do
   jogo. Se o arquivo já existe, pergunta antes.

Os desenhos abertos ficam guardados no navegador, mas o que vale é o arquivo
exportado: limpar os dados do navegador apaga os que não foram gravados.

## Criar com IA

![Uma guerreira criada por texto, de frente, de lado e de costas](exemplos/criar.png)

A aba **Criar** desenha a partir de um texto e já abre o resultado como `.sprite`. A
IA roda no seu computador, sem conta, sem custo e sem mandar nada para a internet.
Precisa de Windows, uma placa NVIDIA de 8 GB e 11 GB livres no disco:

```bash
python sprite.py baixar-ia
```

São 9 GB, que vão para a pasta `pixelforge-ia`, ao lado da pasta do projeto. Para
usar outro lugar, defina a variável de ambiente `PIXELFORGE_IA` com o caminho antes
de baixar e de abrir a interface. Se cair no meio, rode de novo: ele continua. Para
desinstalar, apague a pasta. Quem não baixar usa todo o resto normalmente.

- **Descreva em português.** Só o nome sai genérico: "guerreira" vira um cavaleiro de
  capacete. Preencha cabelo, roupa, o que segura e cores, ou o material de um objeto, e
  a frase é montada para você. Se uma palavra não for entendida, tente em inglês.
- **O contorno sai sempre preto**: a IA ignora o pedido de outro. Dá para trocar a cor
  dele na aba Editar.
- **O primeiro desenho leva uns 40 segundos**, enquanto o gerador liga. Os outros
  levam uns 5.
- **De lado, De costas e Outra pose** usam como modelo o desenho escolhido, com as
  correções que você já fez, e as mesmas cores e símbolos. **De lado** sai sempre
  olhando para a direita, que é o que o motor do jogo espelha para o outro lado.
- **Desenho que veio de um arquivo** não tem descrição guardada. Diga o que ele é antes
  de virar: sem isso, uma fada perde as asas.
- **Confira o resultado.** A IA pode esquecer um acessório ou deixar uma sombra no chão,
  que sai juntando a cor dela com o vazio na aba Editar.
- **Ela não faz os quadros de uma animação**: pede-se um passo, e os quatro quadros
  saem na mesma pose. Para isso existe a aba Animar.

O modelo é o FLUX.2 klein 4B, rodando no stable-diffusion.cpp. A licença do modelo é
Apache 2.0, que permite uso comercial.

## Os comandos

```bash
# grade em branco para desenhar do zero
python sprite.py new 16 16 -o heroi.sprite

# grade -> PNG (nearest neighbor, fundo transparente)
python sprite.py render heroi.sprite -s 12 --outline "#000000"

# PNG -> grade: limpa uma "pixel art" gerada por IA
python sprite.py trace ia.png --colors 8 --bg auto

# o mesmo, usando só as cores da paleta do jogo
python sprite.py trace ia.png --bg auto --palette jogo.gpl

# ilustração comum, sem pixels: escolha o tamanho
python sprite.py trace desenho.png --smooth --cols 48 --colors 16 --bg auto

# conferir no terminal, sem abrir editor de imagem
python sprite.py preview heroi.sprite
python sprite.py palette heroi.sprite

# desenhar só metade; animar; juntar tudo numa folha para o motor
python sprite.py new 16 16 --mirror --palette jogo.gpl -o heroi.sprite
python sprite.py anim heroi.sprite parado
python sprite.py render heroi.sprite -s 8 -o heroi.gif
python sprite.py sheet heroi.sprite -o heroi.png
```

`python sprite.py COMANDO --help` mostra as opções de cada um.

## Como o `trace` funciona

Imagem de IA "pixelada" não é pixel art: os blocos têm tamanho quebrado,
bordas borradas e centenas de cores quase iguais. O `trace` desfaz isso em
cinco passos.

1. **Acha o tamanho do bloco.** Soma o gradiente em cada eixo e procura a
   periodicidade no espectro (FFT). As bordas dos blocos formam um pente de
   picos: a energia aparece na frequência fundamental `1/bloco` e nos
   harmônicos, nunca abaixo dela — por isso escolhemos a *menor* frequência
   forte. Interpolação parabólica dá resolução abaixo do bin, então o bloco
   pode ser 13,8px e não 14.
2. **Encaixa a grade nas bordas.** O bloco da IA muda de tamanho dentro do mesmo
   desenho, então cada linha da grade procura a borda mais próxima em vez de
   andar em passo fixo.
3. **Reduz cada bloco a um pixel** pela mediana do miolo (os 60% centrais),
   ignorando a sangria das bordas borradas.
4. **Recorta o fundo** com flood fill a partir da borda, não por "toda célula
   dessa cor" — assim um olho branco no meio do sprite não vira buraco só
   porque o fundo também é claro.
5. **Agrupa o sprite em tons** (o fundo já saiu): cores quase iguais viram uma
   só, a mediana do grupo. Os símbolos saem numa rampa escuro→claro, então a
   grade no arquivo de texto já lembra o desenho.

Sem `--colors`, saem quantas cores o desenho tiver. Com ele, esse é o máximo, e o
`trace` avisa quantos tons encontrou quando precisa cortar.

**Imagem lisa** (foto, ilustração comum) não tem bloco para medir, e a grade se
agarraria aos contornos do desenho. Com `--smooth` ela fica reta, no tamanho que
você pedir: só `--cols` ou só `--rows` mantém a proporção, e sem nenhum saem 64
pixels no lado maior. Quando a imagem não tem bloco nenhum, o `trace` faz isso
sozinho e avisa; `--no-smooth` obriga a medir. Como a grade corta o contorno em
qualquer ponto, os pixels da beirada que saem misturados com o fundo são trocados pela
cor do contorno, ou apagados. Numa ilustração cheia ele pode medir
um bloco que não existe, e aí é preciso pedir. Conte com um rascunho para corrigir no `.sprite`: olho,
boca e contorno fino costumam pedir acerto à mão. Se o contorno sumir, o
`render --outline` põe um novo.

Se o `.sprite` de saída já existe, o `trace` para sem tocar nele, porque ali
podem estar suas correções. `--force` sobrescreve. O `new` faz o mesmo.

Os dois eixos são medidos separadamente. Se as medidas ficam em relação
harmônica (2x, 3x), a maior é um sub-harmônico vindo do próprio desenho e a
menor é a confiável. Se elas discordam de outro jeito, o desempate é a distância
típica entre uma borda e a seguinte, nos dois eixos juntos.

Se a detecção errar, mande o tamanho na mão: `--cols 32 --rows 32`.

## Uma paleta para o jogo inteiro

`--palette` aceita três formatos, pela extensão:

- `.gpl` — paleta do GIMP
- `.hex` — uma cor por linha, com ou sem `#`
- `.sprite` — usa a `@palette` de um sprite que já existe

Cada tom do desenho vira a cor mais próxima da paleta, e o símbolo é da
paleta: o mesmo caractere é a mesma cor em todos os sprites do jogo. Sem
`--colors`, o sprite usa quantas cores da paleta precisar.

Se dois tons vizinhos caem na mesma cor, o `trace` avisa e deixa cada um com o
seu símbolo:

```
x  #6daa2c    ; 84 px
]  #6daa2c    ; 15 px, mesma cor de x
```

A imagem sai com um verde só, mas a sombra continua marcada na grade. Para ela
voltar, troque a cor de `]` por outra da paleta.

## Animação

O quadro não guarda pixels, guarda **o que se mexe** em relação ao desenho.
Corrigir um pixel na `@grid` corrige todos os quadros de uma vez.

```
@anim  parado  8
4
4  y0-7:0,1
```

A primeira linha tem o nome e os quadros por segundo. Cada linha seguinte é um
quadro: quanto ele dura (em quadros) e o que se move, na ordem escrita.

| Escreve | Move |
|---|---|
| `*:0,-2` | o desenho todo, 2 para cima |
| `y0-7:0,1` | linhas 0 a 7, 1 para baixo |
| `x3-6y12-15:0,-1` | só essa caixa, 1 para cima |

Os números são `x,y`: x cresce para a direita, y para baixo, contando do zero.
`preview --ruler` mostra o desenho com linhas e colunas numeradas.

- Faixa que **desce** achata o corpo; faixa que **sobe** estica, repetindo a
  linha da emenda. Escolha uma linha lisa, longe dos olhos e da boca.
- No cabeçalho, `once` toca uma vez só e `air` avisa que o pé sai do chão.
- `;` abre comentário no fim da linha.

`anim` escreve uma animação pronta no fim do arquivo, para você ajustar:
`parado` (respira), `flutuar` e `dano` (tranco). Se faltar espaço para o
movimento, `pad --top 6` aumenta a grade e renumera as animações.

`exemplos/slime_animado.sprite` tem um pulo inteiro em 5 linhas, e
`exemplos/slime_pulo.gif` mostra o resultado.

## Folha para o motor

`sheet` gera um PNG com uma animação por linha e um quadro por coluna, em
células iguais. Sprites sem animação ficam nas linhas de baixo. O `.json` ao
lado tem:

- `cell` e `animations`: tamanho da célula, linha, quadros, fps e duração de
  cada quadro
- `frames` e `meta`: posição de cada quadro, no formato de atlas do
  TexturePacker (JSON Hash)

Com um arquivo só, a animação se chama `parado`; com vários, `heroi_parado`.

### No Godot 4

O `sheet` também grava um `.tres` (SpriteFrames) com o corte, a velocidade e a
duração de cada quadro. Sprite sem animação entra como animação de um quadro.

1. Grave a folha dentro da pasta do jogo: `sheet heroi.sprite -o jogo/arte/heroi.png`
2. Num `AnimatedSprite2D`, arraste o `heroi.tres` para **Sprite Frames**
3. Para não ficar borrado: Project Settings → Rendering → Textures → Default
   Texture Filter → **Nearest**

O `.png` e o `.tres` podem ir para qualquer pasta, desde que juntos. Rodar o
`sheet` de novo atualiza os dois, e as cenas continuam apontando para o lugar
certo. Mudança feita no `.tres` pelo editor se perde: mude no `.sprite`.

Se já existe um `heroi.tres` que não foi feito pelo `sheet`, ele para sem gravar
nada. Use outro nome, ou `--force` para sobrescrever.

## Simetria

Com `@mirror  even`, a grade tem só a metade esquerda e a direita é espelhada.
Com `odd`, a última coluna é o eixo e não se repete.

- `new --mirror` começa um desenho assim
- `mirror heroi.sprite` copia a metade esquerda para a direita (`--side right`
  faz o contrário), útil para acertar um sprite de IA torto
- `mirror --off` abre a grade inteira, para pôr um detalhe de um lado só

`mirror` e `pad` mostram o resultado na tela; use `-o` para gravar.

## Corrigir um detalhe sem gerar tudo de novo

Esse é o ponto do formato. Gere uma vez, trace para `.sprite`, depois edite o
texto:

```python
sp = Sprite.load('slime.sprite')
sp.palette['S'] = (233, 69, 96, 255)   # cor nova na paleta
sp.grid[6] = sp.grid[6][:3] + 'SS' + sp.grid[6][5:]
sp.render('slime.png', scale=12)
```

Ou simplesmente abra o `.sprite` e troque os caracteres. Nada mais da imagem
se mexe.

## Exemplos

Testes: `python testes/teste.py` (257 verificações, sem framework).

`exemplos/comparativo.png` mostra o caminho inteiro: grade escrita à mão →
PNG → imagem "de IA" simulada (bloco 13,9px, blur, ruído e gradiente) →
grade recuperada → mesma grade com os olhos trocados.

## Formato `.sprite`

- seções começam com `@`: `@name`, `@size`, `@palette`, `@grid` e, se
  precisar, `@mirror` e `@anim`
- na paleta, o **primeiro caractere da linha** é o símbolo; o resto é a cor.
  `@` também é um símbolo válido — a linha só vira cabeçalho quando a palavra
  depois do `@` é uma seção conhecida
- cores: `#rgb`, `#rrggbb`, `#rrggbbaa` ou `none` (transparente)
- `;` começa um comentário no fim da linha da paleta
- `.` é sempre transparente; linhas curtas da grade são completadas com ele

## Próximos passos possíveis

- testar o `trace` com mais imagens reais de IA
