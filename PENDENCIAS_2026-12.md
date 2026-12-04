# Pendências do J4RV15 — o que falta implementar e corrigir

**Data:** 2026-12-04 · **Estado:** o que está medido, não o que se suspeita.

Este documento é o inverso do relatório de auditoria: o auditoria diz o que
está bem, este diz **o que falta**. Cada item foi medido com um comando que
está escrito à mão, para que qualquer pessoa possa repeti-lo e ver o mesmo
resultado — ou ver que deixou de ser verdade.

A regra do projecto que está por trás disto tudo: **uma definição sem
escritor é uma linha num readme**. E o inverso também vale: **uma função que
ninguém chama é código morto**, que se paga em cada leitura do ficheiro e
nunca devolve nada.

---

## 1. Como o inventário foi feito

Quatro varreduras mecânicas sobre os ficheiros **rastreados** pelo git
(`git ls-files`), sem leitura de opinion e sem ferramentas de terceiros:

| Varredura | O que perguntou | Como |
|---|---|---|
| escritores órfãos | que funções de `memory/config_manager.py` nunca são chamadas | `re` sobre o código de cada ficheiro, excluindo o próprio `config_manager` |
| definições sem painel | que definições são lidas e nunca escritas | o mesmo varrimento, sobre `get_*` e `save_*` |
| código morto | que funções não são chamadas por ninguém | o mesmo varrimento, em `core/` e `actions/` |
| descrições de acções | que acções nomeiam uma ferramenta que não existe | a descrição de cada `TOOL` contra o registo de ferramentas |

```bash
cd ~/Projects/J4RV15
.venv/bin/python - <<'PY'
import re, subprocess
from pathlib import Path
tracked = [t for t in subprocess.run(["git","ls-files"],capture_output=True,text=True)
           .stdout.splitlines() if t.endswith((".py", ".pyw"))]
src = {t: Path(t).read_text(encoding="utf-8", errors="replace")
       for t in tracked if Path(t).exists()}
for w in re.findall(r"^def (save_\w+)\(", src["memory/config_manager.py"], re.M):
    callers = [t for t, b in src.items()
               if t != "memory/config_manager.py" and re.search(rf"\b{w}\s*\(", b)]
    print(f"{w:32s} {len(callers)}")
PY
```

---

## 2. Prioridade 1 — o que já custa comportamento ao utilizador

### 2.0 Os dezassete módulos — FEITO NESTA RODADA

**Este era o achado mais grave da auditoria, e era uma repetição de um defeito
que o próprio `AGENTS.md` já documentava.** A regra do projecto é uma frase:
*"nunca construir um path para as definições à mão"*, e o `AGENTS.md` conta
como foi medido o custo de a violar.

**Dezassete módulos construíam o caminho à mão** — oito em `actions/`, nove em
`plugins/` — e um deles (`actions/screen_processor.py`) era também um **segundo
escritor** do ficheiro, com `write_text` e sem o trinco. Medido, num
subprocesso com a instalação de sistema fingida:

```
actions.computer_settings  -> KeyError: 'gemini_api_key'
actions.desktop             -> KeyError: 'gemini_api_key'
actions.file_processor      -> KeyError: 'gemini_api_key'
plugins.build_guide         -> leu a configuração errada (a da árvore de código)
```

O `KeyError` é a prova: o módulo **leu um ficheiro** — mas não o ficheiro onde
o programa diz que as definições estão.

**Porquê ninguém reparou:** na instalação deste utilizador
(`~/.local/share/J4RV15/app`) o código e as definições estão lado a lado, e o
caminho escrito à mão está certo. Só o **pacote de sistema** (Debian, Arch —
`packaging/debian/rules` e `packaging/arch/PKGBUILD` escrevem o marcador
`.system-install`) os separa. E é aí que a app fica muda: sem chave, sem token,
com um `KeyError` a meio de uma acção.

**O que foi feito (ver §6):** os dezassete migrated-se, a **origem**
(`Plugins_Extras/`) migrate-se com eles, e `core/_settings_tests.py` — a regra
tornada executável — mantém a contagem a zero.

### 2.1 Dez definições que são lidas e nunca escritas — FEITO NESTA RODADA

> **FEITO — 2026-12-04.** As dez têm ecrã e escritor. Um painel
> (`gui/overlays.py:SettingsOverlay`, aberto por **⚙ → 🎛 ASSISTANT
> SETTINGS**) mostra as dez; cinco escritores novos vivem em
> `memory/config_manager.py` (`save_tasks_max_parallel`, `save_video_where`,
> `save_operator_contact`, `save_dashboard_https`, `save_ui_language`) e os
> cinco leitores que existiam já são usados pelo painel. Os cinco leitores
> que liam o ficheiro por conta própria perguntam agora ao gestor
> (`get_tasks_max_parallel()`, `get_video_where()`, `get_operator_contact()`,
> `get_dashboard_https()`, `get_ui_language()`). **74 checks** em
> `core/_settings_screen_tests.py`, com **32 falhas** contra o código antigo.
> A tabela abaixo fica como a medição do antes.

*Medido: o escritor existe (ou não existe) e nunca é chamado; o leitor existe
e é chamado.*

| Definição | Onde é lida | Para que serve | O que acontece hoje |
|---|---|---|---|
| `ui_scale` | `ui.py:146` | o factor de escala do Qt | o ecrã usa sempre a escala automática |
| `thinking_enabled` | `main.py:2275` | o modelo pensa antes de responder | nunca ligado |
| `turn_tuning` | `main.py:2241` | o limiar e a temperatura do turno | o valor de origem, sempre |
| `proactive_audio_enabled` | `main.py:2219` | o assistente fala sem ser perguntado | nunca ligado |
| `media_resolution` | `main.py:2261` | a resolução das pictures no Live | sempre `medium` |
| `tasks_max_parallel` | `core/tasks/desktop.py:39` | quantas tarefas de fundo correm ao mesmo tempo | sempre 2 |
| `video_where` | `actions/video_player.py:81` | onde o YouTube abre | sempre no ecrã do assistente |
| `operator_contact` | `core/weather_met.py:78` | como o MET contacta quem corre o programa | o endereço do projecto |
| `dashboard_https` | `dashboard/server.py:797` | o painel do telefone em HTTPS | HTTP |
| `ui_language` | `core/i18n.py:49` | o idioma da interface | o que o `en.json` diz |

**Não é um bug de leitura.** Cada um destes leitores está correcto; o que
falta é o **escritor** — o botão no ecrã, ou a acção que o modelo chama. Sem
isso, a definição vale o que o seu valor de origem vale, e o readme que a
promete é mentira.

**Quanto custa:** pouco código, e cada uma delas precisa de três coisas: um
escritor (`save_*`), algo que o chame (um ecrã ou uma acção) e um leitor que
já existe. Faltam as duas primeiras.

**Como resolver, por ordem de atendimento sugerido:**

1. `media_resolution` — é a que mais tokens custa: `medium` corta a picture
   que entra na sessão. Um botão no drawer **CONTROLS** com `low / medium /
   high / default` resolve.
2. `turn_tuning` — os valores são um parágrafo de números; um ecrã com
   deslizadores, ou um ficheiro, resolve.
3. `proactive_audio_enabled` — um interruptor de um booleano.
4. `thinking_enabled` — um interruptor, **mas** com a ressalva do §2.3.
5. `ui_scale` — um interruptor com `auto / 1.0 / 1.25 / 1.5`.
6. `dashboard_https` — um interruptor no painel do dashboard, **mas** com a
   ressalva do §2.3: hoje a instrução manda editar o ficheiro à mão.
7. `video_where` — um interruptor de duas opções; o plugin já sabe as duas.
8. `tasks_max_parallel` — um interruptor de 1 a 4.
9. `operator_contact` — um campo de texto. **Atenção:** os termos do MET
   Norway pedem um `User-Agent` que identifique quem opera o programa; hoje
   identifica o projecto, o que é aceitável mas não cumpre o que foi pedido.
10. `ui_language` — ver §2.2.

> **Cuidado com `ui_scale`:** o valor de origem é a escala **automática**, e
> `ui.py` faz `get_ui_scale() or _auto_ui_scale()` — o `0` (falsy) é o
> "auto". Um painel que escreve `0` como opção tem de escrever `0`, não
> `1.0`, ou o ecrã deixa de ser automático sem o utilizador pedir.

> **`tasks_max_parallel` e `video_where` já têm o seu valor de origem
> correcto** — 2 e `display`. São duas definições que já estão bem, e que
> ficam melhor com um interruptor.

### 2.2 A interface não traduz nada — e a definição que a manda traduz não tem escritor

`core/i18n.py` e `locales/en.json` (16 chaves) existem e funcionam. O que
falta é o **lado da interface**:

* `i18n.t()` / `i18n.phrase()` são usados por `gui/lock_screen.py` e por
  alguns plugins (`holo_desk`, `planet_watch`, `printer_control`,
  `smart_home`).
* **Todo o resto da interface** — `gui/window.py`, `gui/widgets.py`,
  `gui/hud.py`, `gui/overlays.py`, `gui/providers_panel.py` — tem o texto
  em inglês escrito à mão.

E a definição que deveria decidir isso, `ui_language`, é lida em
`core/i18n.py:49` (`load_api_keys().get("ui_language")`) e **não tem escritor**:
não existe `save_ui_language`, e nada escreve a chave. É a **rampa 4** da
escada da linguagem (`core/language.py`) — ou seja, a decisão de que idioma a
interface fala está tomada por um valor que ninguém pode mudar.

> **PARCIALMENTE FEITO — 2026-12-04.** `save_ui_language()` existe e o painel
> escreve-a, e o leitor (`core/i18n.py`) pergunta ao gestor. Mas **a interface
> continua em inglês**: `ui_language` decide a linguagem de que as frases do
> assistente caem por omissão e a que os plugins respondem — as *chains* dos
> menus são hard-coded em inglês em `gui/`, e um idioma precisa do seu
> catálogo (`locales/<tag>.json`) para ter frases próprias. O readme diz isto
> com todas as letras. Traduzir a interface inteira continua por fazer (§7).

**Quanto custa:** grande, se for a sério. Traduzir a interface inteira é
dezenas de cadeias. A versão honesta e barata é: **pôr `ui_language` no painel
de providers com um escritor, e dizer no readme que a interface está em
inglês** — o readme passa a ser verdade e a escada deixa de ter uma rung
morta.

### 2.3 Três instruções que mandam escrever o ficheiro à mão — FEITO NESTA RODADA

> **FEITO — 2026-12-04.** As três apontam agora para o escritor e para o
> painel; o `core/_settings_screen_tests.py` verifica, por texto, que a
> instrução não volta.

**A)** `main.py:2273`, no bloco que monta a configuração do Live:

```python
# way for a future release to behave differently. Set "thinking_enabled"
# in config/api_keys.json to true to let it reason instead.
if get_thinking_enabled():
```

**B)** `memory/config_manager.py:308`, na docstring de `get_turn_tuning()`:

```python
Turn it on with "turn_tuning": {"enabled": true} if your own microphone and
speaking pace suit it.
```

**C)** `dashboard/server.py:791` e `:1281`, na docstring e no arranque do
dashboard:

```python
Turn it on with "dashboard_https": true in config/api_keys.json if
the network is one where that matters
```

As três dizem para editar `config/api_keys.json` à mão. Isso é exactamente
o que a regra do projecto proíbe: **`memory/config_manager.py` é o único
escritor** das definições. A instrução está dentro do código, não num
readme — o pior sítio, porque é lida por quem programa. E a (C) é a pior
das três, porque é a que aparece **no ecrã** (`print(...)` no arranque) e
não num ficheiro.

**Como resolver:** escrever cada uma para apontar para o escritor
(`save_thinking_enabled`, `save_turn_tuning`, e um `save_dashboard_https`
que ainda não existe) e, se a definição continuar sem painel, dizer isso no
comentário — *"não há painel ainda; o valor vem do ficheiro"* — em vez de
mandar editar o ficheiro.

### 2.4 Um `ImportError` engolido, que deixa o ramo correcto nunca correr

`plugins/gods_eye.py:173`:

```python
try:
    from memory.config_manager import get_plugin_setting
    val = get_plugin_setting(_NS, key)
    ...
except Exception:
    pass
```

**`get_plugin_setting` não existia.** Em `memory/config_manager.py` o que há
era `get_plugin_config(namespace)`. A excepção era apanhada e engolida, e o
código seguia para o ramo seguinte — que é o que a própria docstring do plugin
descreve como o defeito que *"já foi corrigido"*:

> *"This used to look for `core.settings`, which does not exist, and then read
> api_keys.json itself; the ImportError was swallowed, so the first branch
> never ran and the file was read behind the manager's back."*

O mesmo defeito, com outro nome. E o ramo seguinte **lê o ficheiro à mão**
(`plugins/gods_eye.py:191`), o que o punha na lista do §2.0.

**Corrigido nesta ronda:** `get_plugin_setting(namespace, key)` existe agora em
`memory/config_manager.py`, o plugin pergunta por ela, e o ramo que lia o
ficheiro por conta própria desapareceu (o §2.0 trata do resto).

**Ainda em aberto:** nada escreve as preferências deste plugin. `default_mode`
e as outras são lidas (`_setting("default_mode", "normal")`) e **nunca
escritas** — nem por `save_plugin_config("gods_eye", …)`, nem por
`update_config`. São preferências de um plugin que não se podem mudar, e
precisam de um escritor e de um ecrã — ou de uma acção que o modelo chame.

### 2.5 Um provider sem prazo próprio (corrigido nesta ronda)

Encontrado ao ligar o OmniRoute, e **já corrigido** — fica escrito porque o
modo de o repetir importa:

`core/gemini.py` dava a todos os degraus da escada o prazo do *tier*
(10 segundos, o mínimo que a API do Google aceita). Medido no gateway local:

| Chamada | Tempo |
|---|---|
| primeira, depois de ocioso | **23 s** |
| seguinte, já acordado | 0,7 – 1,8 s |

O gateway resolve o alias (`auto/best-chat`) para um modelo que depois tem de
acordar. Com 10 s de prazo, essa primeira resposta era cortada a meio, a
resposta não chegava, e um pedido feito **para poupar um token do Gemini**
voltava vazio — e, sem chave do Gemini configurada, a escada ficava só com o
degrau do provider: nada respondia.

**Correcção:** `PROVIDER_TIMEOUT_MS = 45_000` — um degrau que é mais lento
que os outros não pode ser também o primeiro a desistir. Teste em
`providers/_tests.py` (`test_the_provider_rung_gets_its_own_deadline`),
escrito primeiro e corrido contra o código antigo: falhava com
`10000ms for a tier of 10000ms`.

---

## 3. Prioridade 2 — cobertura de testes que falta

### 3.1 `core/screenview.py` não tem suíte própria

**3425 linhas**, e é o módulo que faz a captura, a máscara das janelas do
assistente, a detecção de ecrãs e a integridade de processos no Windows.
A cobertura actual é **indirecta**:

| Suite | O que toca do `screenview` |
|---|---|
| `core/_mask_tests.py` | a máscara (`masked_capture`, `own_window_rects`) |
| `actions/_computer_control_tests.py` | o `screenview` como dependência da acção |
| `core/_atspi_tests.py`, `tools/_validate_accessibility_tests.py` | a ponte de acessibilidade |
| `core/_names_tests.py` | o nome da app nos ecrãs |

**Falta:** uma suíte própria para o `screenview` — sobre a escolha do ecrã
quando há dois, a captura em Wayland vs X11, o rectângulo das janelas
próprias por *output*, e a degradação limpa quando o `grim` não existe.

**Como resolver:** `core/_screenview_tests.py`, no mesmo formato das outras
suítes (`python core/_screenview_tests.py`, imprime `N passed, M failed`).

### 3.2 `core/phonegate.py` — uma superfície que ninguém chama

80 linhas, e é um **emblem de compatibilidade** com o Torvis: este projecto
não tem serviço de telefone, e estas funções existem com os mesmos nomes
para que um plugin escrito para os dois carregue e se comporte aqui. Não é um
defeito.

Mas dentro dessa superfície, quatro funções não são chamadas por nada neste
repositório: `unbind`, `can_ask`, `confirmed_run`, `pending_count`. Continuam
a estar lá **de propósito** — é a superfície que o Torvis usa. Se algum dia o
emblem for removido, estas quatro vão com ele.

**Decisão a registar:** manter, e escrever o porquê numa linha no topo do
ficheiro — que é o que evita que a próxima pessoa as apague como "código
morto" sem ser esse o caso.

### 3.3 `core/screenview.py:outranks_us` — código morto de facto

`outranks_us(pid)` diz se um processo corre acima do nível de integridade do
assistente (janela de administrador, no Windows). Está escrito, tem docstring,
e **não é chamada por ninguém**.

**Histórico:** o agente de ecrã clicava outra vez numa message box do Windows
(medido em 2026-10-20) porque o nível não podia ser lido. A função ficou
órfã quando o fluxo mudou.

**Opções:** (a) usá-la no `core/screenact.py` antes de clicar — o que é o
comportamento que a docstring descreve e que hoje não existe; (b) apagá-la.
Recomenda-se **(a)**: está escrita, testada por leitura e é a razão de o
Windows não roubar o cursor.

---

## 4. Prioridade 3 — código morto e dívida menor

### 4.1 Quatro escritores sem chamador

| Escritor | Porquê está órfão | Acção |
|---|---|---|
| `save_api_keys` | o ecrã de setup escreve por `update_config(gemini_api_key=…)` | apagar, ou deixar e marcar |
| `save_assistant_config` | o ecrã de setup escreve por `update_config(assistant_name=…, user_name=…)` | apagar, ou deixar e marcar |
| `save_coding_provider` | o painel de providers escreve o bloco inteiro com `save_providers(…, coding=…)`, num único ficheiro | apagar |
| `save_sidecar_first` | o mesmo: `save_providers(…, sidecar_first=…)` | apagar |

Os dois primeiros são a **mesma coisa** que `update_config` — que é o que a
regra do projecto nomeia como o escritor de topo. Os dois últimos existem
porque o painel escrevia cinco vezes o mesmo ficheiro; o `save_providers`
resolveu isso e eles ficaram para trás.

**Acção:** apagá-los. São quatro funções curtas, e cada uma delas que fica é
uma porta que alguém pode abrir sem saber que a outra está trancada.

### 4.2 `AGENTS.md.bak.*` na raiz

Três ficheiros de cópia de segurança do `AGENTS.md` (5 KB, 11 KB, 22 KB) na
raiz do projecto. Não estão rastreados pelo git (o `.gitignore` apanha-os),
mas estão no disco e aparecem em qualquer `ls`.

**Acção:** apagá-los. São cópias de uma versão anterior do ficheiro de
instruções; o ficheiro actual está no git.

### 4.3 Sem dívida de marcadores

`TODO`, `FIXME`, `XXX` e `HACK` em todo o projecto: **um** achado, e é um
falso positivo — `actions/dev_agent.py:241` é uma instrução *para o modelo*
("no placeholders, no '# TODO'").

---

## 5. O que foi verificado e está inteiro

Para não repetir trabalho, e para que ninguém tenha dúvida destes pontos:

| Verificação | Resultado |
|---|---|
| A tabela de plugins do readme contra o disco | **40 = 40**, nenhum de um lado sem o outro |
| Descrições de acções que nomeiam outra ferramenta | só `computer_settings` → `undo`, e `undo` existe (`actions/undo.py`, coberto por `actions/_undo_tests.py`) |
| `core/gemini.py:rest_request` | **não** é código morto: é usado por `plugins/_planet_live.py` (e pelas cópias em `Plugins_Extras/`) |
| O instalador de plugins contra a origem | `tools/install_plugins.py --dry-run` → **0 ficheiro(s) instalado(s)**, ou seja, a origem e o destino estão alinhados |
| Marcadores de dívida | nada (ver §4.3) |
| Traduções | `core/i18n.py` + `locales/en.json` (16 chaves) existem e são usados — mas só pelo ecra de bloqueio e por alguns plugins (ver §2.2) |
| Quem decide onde vivem as definições | `core/paths.py` — e `gui/window.py:648` **já** pergunta (`gui/theme.py:65`, `CONFIG_DIR = config_dir()`); `core/gemini.py` e `main.py` **já** perguntam, com um recurso de reserva. Os dezassete do §2.0 são os que não |
| Quem escreve as definições | `memory/config_manager.py` — **excepto** `actions/screen_processor.py:52`, que escreve `camera_index` à mão (ver §2.0) |
| Quem escreve as definições, depois do §2.1 | `memory/config_manager.py` e mais nada — o painel das definições **não** escreve o ficheiro: entrega os valores à janela, e a janela pergunta ao gestor (`gui/window.py:_apply_settings`) |

---

## 6. O que esta ronda já corrigiu

| Item | Onde | Como foi provado |
|---|---|---|
| Máscara das janelas do assistente nas pictures | `core/screenview.py:masked_capture()` | 73 checks em `core/_mask_tests.py` |
| A workspace activa é **por output** | `core/wayland.py:active_workspaces()` | medido: eDP-1 pintou 1 939 140 de 2 073 600 píxeis |
| `barge_in.mode` com ecrã e escritor | `gui/window.py` + `memory/config_manager.py` | 30 checks em `core/_barge_tests.py` |
| `barge_in.record` com ecrã e escritor, e o registo para a pasta de estado | idem | 44 checks, com o path medido num subprocesso |
| **Comando de voz** para alternar `barge_in.mode` | `core/bargein.py` + `actions/set_barge_in.py` + `main.py` | 61 checks; 3 falhas contra o código antigo |
| **OmniRoute** no catálogo, com duas entradas | `providers/llm_openai.py` | 142 checks em `providers/_tests.py` |
| **O degrau do provider tem prazo próprio** | `core/gemini.py:PROVIDER_TIMEOUT_MS` | o teste falhava com `10000ms` e passa com `45000ms` |
| **Os dezassete módulos com o caminho à mão** migraram-se para o resolvedor | `memory/config_manager.py` + `core/paths.py` | 21 checks em `core/_settings_tests.py`; 19 falhas contra o código antigo (`KeyError: 'gemini_api_key'`) |
| **O segundo escritor do ficheiro** deixou de escrever | `actions/screen_processor.py` | a escrita passou por `update_config()` |
| **O `ImportError` engolido** do `gods_eye` deixou de ser engolido | `memory/config_manager.get_plugin_setting()` | a função passou a existir |
| **As dez definições lidas sem ser persistidas** têm ecrã e escritor | `gui/overlays.py:SettingsOverlay` + `gui/window.py:_apply_settings` + `memory/config_manager.py` | 74 checks em `core/_settings_screen_tests.py`; **32 falhas** contra o código antigo |
| **Os cinco leitores** deixaram de abrir o ficheiro das definições | `core/tasks/desktop.py`, `actions/video_player.py`, `core/weather_met.py`, `dashboard/server.py`, `core/i18n.py` | a suite lê o AST de cada um e falha se encontrar `load_api_keys` |
| **As três instruções** que mandavam editar o ficheiro à mão deixaram de mandar | `main.py`, `memory/config_manager.py`, `dashboard/server.py` | a suite procura as frases pelo texto |

---

## 7. A ordem que se recomenda

1. **§2.2** — traduzir a interface (as cadeias de `gui/`), que é grande. A
   parte barata já está feita: o escritor de `ui_language` existe e o readme
   diz que a interface está em inglês.
2. **§2.4** — as preferências do `gods_eye`, que ainda não se podem mudar
   (o `ImportError` engolido já foi corrigido).
3. **§3.1** — a suíte do `screenview`.
4. **§3.3** — `outranks_us` usada no `screenact.py`, ou apagada.
5. **§4.1 / §4.2** — limpeza: quatro escritores e três `.bak`.

> O §2.1 (os dez painéis), o §2.3 (as três instruções) e o §2.0 (os
> dezassete módulos) **já não estão nesta lista**: foram feitos nesta ronda,
> e o §6 diz como cada um foi provado.

Cada item desta lista cabe num commit. E cada um deles segue a regra do
projecto: **o teste escreve-se antes da correcção, e corre-se contra o
código com o defeito**, para provar que apanha o caso.
