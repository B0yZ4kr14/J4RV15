# MARK LX — auditoria completa do MCode, do JARVIS e do host Wayland

**Data:** 1 de dezembro de 2026
**Máquina:** Omarchy / Hyprland 0.56.2 / wlroots, XDG_SESSION_TYPE=wayland
**Projecto:** `/home/b0yz4kr14/Projects/JARVIS/Mark60` (workspace) e
`~/.local/share/JARVIS-MarkLX/` (instalação viva)
**Alvo:** "Corrija, aprimore e REFATORE a instalação do JARVIS — MARK LX no host local."

---

## 1. Resumo

| | |
|---|---|
| Defeitos reais encontrados no host | **13** |
| Defeitos corrigidos | **13** |
| Novos ficheiros | `core/resample.py`, `core/screeninput.py`, `core/_resample_tests.py`, `core/_install_tests.py`, `tools/validate_wayland.py` |
| Ficheiros alterados | `main.py`, `ui.py`, `core/audio_devices.py`, `core/presence.py`, `core/language.py`, `core/voiceid.py`, `core/screenact.py` (doc), `actions/screen_processor.py`, `requirements.txt`, `tools/install_marklx.py`, `tools/validate_wayland.py`, `Plugins_Extras/*` (4 plugins) |
| Suítes de teste | **15**, 1007 asserções, **0 falhas** |
| Validação real no Wayland | **17/17** |
| Auditoria REA da instalação | **0 exposições** |

A frase que resume a sessão: **o assistente estava surdo e a falar por um
intermediário que não existe.** O microfone era aberto a 16 kHz num hardware
que só aceita 44,1 kHz; a captura de ecrã passava pelo XWayland; e três
plugins conduziam o computador por X11, que numa sessão Wayland nativa não
move nada. Nenhum destes defeitos complain — todos apareciam como "o Jarvis
não me ouve" e "o que é que ele está a ver?".

A segunda metade da sessão é a da **instalação**: a janela chamava-se
"python3" no compositor, o ambiente virtual vivia emprestado à *outra*
aplicação, e o log acumulava sessões diferentes uma dentro da outra.

A terceira é a das **funcionalidades adormecidas**: o modelo de voz (29 MB)
estava instalado sem o runtime que o lê, e o detector do idioma do texto
escrito não estava declarado em lado nenhum — faltava a dependência inteira.

---

## 2. Inventário — o que o MCode traz

### 2.1 Skills (catálogo local, ~90)

O MCode carrega skills por Plugin e por âmbito. As famílias relevantes para o
MARK LX são:

| Família | Skills | Para quê |
|---|---|---|
| **Áudio/vídeo** | `ffmpeg-skill`, `mcode-tools-master`, `image-generation` | geração e análise de media |
| **Documentos** | `pdf`, `word:docx`, `ppt:pptx`, `excel:xlsx`, `book-to-skill` | leitura e produção de documentos |
| **Navegador** | `browser-use`, `control-in-app-browser`, `browser-skill` | automação web |
| **Código** | `code-review`, `init`, `skill-creator`, `skill-refiner`, `diagnose-crash` | ciclo de desenvolvimento |
| **Reverse engineering** | `reverse-engineer-anything` | análise de binários com REA |
| **Infra** | `deploy-website`, `edit-deployed-website`, `visual-page` | publicação |
| **Omarchy** | `omarchy`, `omarchy-app` | desktop, janelas, temas |
| **Diagnóstico** | `diagnose-crash` | core dumps do systemd |
| **Financeiro** | 23 skills `financeiro-*` | contabilidade, API, frontend |

### 2.2 Servidores MCP

| Servidor | Ferramentas | Categorias |
|---|---|---|
| **`mcp__rea__`** | **274** | análise nativa (ELF/PE/Mach-O), JavaScript/Electron, Web/CDP, Android/DEX, OCI, device-automation, reconstrução, auditoria de release |
| **`mcp__omniroute__`** | **110** | Notion, Obsidian, `local_corpus`, gamification, `github_skills_search/scan/install`, `web_search` (24 provedores), gestão de chaves/combos |
| *on-demand do MCode* | 13 | `browser`, `space_*` (9) |

**REA — as 274 ferramentas, por família**

- **Nativo (ELF/PE/Mach-O):** `analyze_function`, `batch_decompile`,
  `procedure_pseudo_code`, `procedure_assembly`, `search_procedures`,
  `list_procedures`, `binary_overview`, `binary_session`,
  `annotate_native_function`, `address_name`, `address_to_file_offset`,
  `build_call_path`, `analyze_swift_types`.
- **JavaScript / Electron:** `analyze_javascript_application`,
  `analyze_web_bundle`, `capture_electron_scenario`, `inspect_electron_page`,
  `inspect_electron_fuses`, `observe_javascript_runtime`,
  `reconcile_javascript_runtime`, `list_javascript_runtime_targets`,
  `export_web_scripts`.
- **Web / CDP:** `list_browser_targets`, `inspect_web_page`,
  `observe_web_session`, `observe_web_execution`, `capture_browser_scenario`,
  `compare_web_captures`, `discover_webmcp_tools`.
- **Android:** `inspect_android_class`, `inspect_android_method`,
  `inspect_android_package`, `decode_android_resources`,
  `trace_android_references`, `project_android_application_graph`,
  `capture_adb_screen`, `inspect_adb_device`.
- **Outros:** `inspect_oci_image_layout`, `act_on_build_computer`,
  `build_reconstruction_obligation_ledger`, **`audit_release_exposure`**.

**OmniRoute — as 110 ferramentas, por família**

`notion_*` (pesquisar, ler, anexar, base de dados), `obsidian_*` (ler,
anexar, remendar, apagar, estado), `local_corpus_*` (pesquisar e ler um
corpus local em modo leitura), `gamification_*` (XP, medalhas, ranking),
`omniroute_github_skills_search/scan/install` (importar skills da
comunidade), `omniroute_web_search` (24 provedores), mais as ferramentas de
chaves, combos, modelos, providers, memória, health, MCP e cost.

> **Nota de âmbito:** `omniroute_github_skills_search` está **indisponível**
> neste ambiente — o servidor MCP responde
> `Insufficient MCP scopes … Missing: read:skills`. As skills da comunidade
> têm de ser buscadas por `web_search`/GitHub até que o scope seja concedido.

### 2.3 Plugins MCode

Os Plugins do MCode fornecem Apps (Notion, Obsidian, Discord, Google,
GitHub, Slack…), Hooks, Subagents e Skills adicionais. O `mcode-tools` CLI
(`/usr/bin/mcode-tools`) descobre e invoca os Apps; o `skill`
`mcode-tools-master` é a porta de entrada obrigatória antes de qualquer
comando `mcode-tools`.

---

## 3. Inventário — o que o JARVIS tem

| Camada | Quantidade | Observações |
|---|---|---|
| **Acções** (`actions/`) | 27 ficheiros, **23 activas** | `background_tasks`, `browser_control`, `computer_control`, `computer_settings`, `desktop`, `dev_agent`, `file_controller`, `habits`, `open_app`, `persona`, `presence`, `proactive`, `recall_conversation`, `reminder`, `reverse_engineering`, `routines`, `send_message`, `set_language`, `video_player`, `voice_id`, `weather_report`, `web_search`, `window_control` |
| **Plugins** (`plugins/`) | **40 skills**, **33 `guarded`** | ver lista completa abaixo |
| **Providers** (`providers/`) | 10 módulos | `llm_openai`, `stt_whisper`, `tts_piper`, `tts_elevenlabs`, `tts_system`, `engine_pipeline`, `registry`, `schema`, `base`, `audio` |
| **Agents** (`agents/`) | 2 | `general.md`, `researcher.md` |
| **Core** (`core/`) | 55 módulos + `routines/` (4) + `tasks/` (9) | motor: áudio, ecrã, idioma, presença, memória, voz, REA |
| **GUI** (`gui/`) | 13 módulos | `window.py` (3678 linhas), `overlays.py` (1959), `hud.py` (1097), `providers_panel`, `theme`, `style` |

**Os 40 plugins** (`.` = não guarded, `G` = guarded — age sobre dados
privados ou sobre o computador, logo exigem confirmação por voz):

```
G aircraft_report      G build_guide         G calendar_control
G calorie_counter      G chat_takeover       G cloud_agent
. coingecko_crypto     G discord_contact     G disk_map
. document_review      G excel_writer        G face_lock
G fridge_chef          G game_updater        G gesture_control
G gmail_control        G gods_eye            G holo_desk
G home_assistant       G jarvis_reminder     G maps
G navegador            G netflix_control     G network_radar
G obsidian_vault       G planet_watch        G printer_control
. quiz                 G shape_studio        . shopping_list
. show_visual          G smart_home          . spaced_repetition
G spotify_music        G telegram_remote     G upload_video
. water_reminder       G whatsapp_call       G whatsapp_guard
G youtube_video
```

---

## 4. Boas práticas (com fonte)

| Prática | Fonte | Aplicação ao MARK LX |
|---|---|---|
| Wayland não permite a um programa conduzir outro pelo display server; o compositor oferece a porta (`grim`, `hyprctl`, `wtype`, `ydotool`) | [wlroots/Wayland security](https://wayland.freedesktop.org/) | `core/wayland.py` — já era a arquitectura do projecto |
| `wlr-screencopy-unstable-v1` via `grim` é preferível ao portal PipeWire para capturas | ADR-0001 do Omarchy-AI | `core/wayland.capture_output()` |
| `ecosystem:enforce_permissions` desligado por omissão no Omarchy (senão: frames pretos) | Omarchy | verificado: `false` neste host |
| Input no Wayland não passa pelo portal: usa `/dev/uinput` (como o `ydotool`) | [wlroots input](https://gitlab.freedesktop.org/wlroots/wlroots) | `core/wayland.click()` |
| `xdg-desktop-portal-hyprland` não tem RemoteDesktop | portal do Hyprland | o input passa por `wtype`/`ydotool` |
| Hyprland 0.55+ usa **Lua** no `hyprctl dispatch` | [Hyprland 0.56 changelog](https://github.com/hyprwm/Hyprland) | `core/wayland.dispatch()` tenta Lua e recorda a variante |
| Capturar o monitor **antes** de mapear a layer-shell surface, senão o editor aparece na própria captura | Omasnap | o HUD do MARK LX é um widget filho da janela principal — não há layer-shell |
| O `window_id` (app_id) tem de coincidir com o `.desktop` para o lançador reconhecer a janela | wlroots `xdg-foreign` | **corrigido** (§5.6) |

---

## 5. Defeitos encontrados e corrigidos

### 5.1 O assistente estava surdo — taxa de amostragem recusada

**Sintoma.** O `SEND_SAMPLE_RATE` é 16 kHz e o microfone era aberto a essa
taxa. Neste host **nenhum** dispositivo de hardware a aceita:

```
[0] HDA Intel PCH: ALC3204 Analog (hw:0,0)   → Invalid sample rate (PaErrorCode -9997)
[14] TG621                                     → Invalid sample rate
[16] Microphone Effects                        → Invalid sample rate
```

Só o `default` do ALSA (a ponte PipeWire) abria a 16 kHz — e **grava
silêncio**, porque o servidor de som é dono do dispositivo real. Resultado:
o assistente ouvia, não ouvia nada, e não havia erro nenhum.

**Correcção.**
1. `core/audio_devices.negotiate_rate()` — pergunta ao dispositivo a taxa
   que ele aceita de facto e devolve a dele quando a desejada é recusada.
2. `core/resample.py` (novo) — converte o áudio para 16 kHz com um
   **filtro passa-baixa de sinc janelado** (sem ele, o que está acima do
   novo Nyquist volta para dentro da faixa da fala) e com o **estado do
   filtro guardado entre blocos** (sem ele, cada bloco de 20 ms teria um
   clique).
3. `main.py` — o microfone abre à taxa negociada e a conversão acontece uma
   vez, no topo do callback; abaixo dela (wake word, cancelamento de eco,
   barge-in, voiceprint, modelo) continua tudo a 16 kHz, como antes.

**Comprovado:** `[JARVIS] 🎤 Microphone runs at 44100 Hz — converted to 16000 Hz for the model`,
e o `core/_resample_tests.py` novo (15 asserções) confirma taxa, tom,
anti-aliasing, amplitude e ausência de cliques.

### 5.2 O host tinha o microfone sem ganho

`amixer -c 0 get Capture` → **Capture 0 [0%]**. Com o ganho a 0% o ALSA
entregava silêncio. Corrigido para 70% (`Capture 44 [70%] [15.75dB]`), e o
nível passou de pico 48 para pico 9666 no dispositivo integrado.

### 5.3 Um driver defeituoso matava o assistente inteiro

O dispositivo "TG621" (auscultador Bluetooth) **corrompe o heap do
PortAudio** quando é aberto: `malloc(): invalid size (unsorted)`,
`double free or corruption (out)`. A enumeração de dispositivos da app
abria-o em processo → a app morria no arranque.

**Correcção.** Todas as perguntas feitas a um dispositivo passaram a ser
feitas num **processo filho** (`core/audio_devices._probe_child`). Se o
filho morre, o dispositivo é descartado e a app vive. A enumeração passou a
ser paralela (6 filhos), para não congelar o thread do Qt.

### 5.4 A captura de ecrã passava pelo XWayland

`actions/screen_processor._capture_screen()` usava `mss` — que lê o servidor
X. Numa sessão Wayland isso devolve a raiz do XWayland, **vazia**. O
assistente descrevia um ecrã preto com o ecrã cheio de coisas.

**Correção.** A captura passa por `core.screenview.capture()`, que já escolhe
`grim` no Wayland e `mss` no X11; o `mss` ficou importado só quando é
preciso. **Comprovado:** 1280×720 com conteúdo real (tons 0–255).

### 5.5 Três plugins conduziam o computador por X11

`upload_video`, `youtube_video` e `discord_contact_hardened` importavam
`pyautogui` no arranque. Numa sessão Wayland nativa isso: (a) abre o display
X e imprime `Xlib: extension "MIT-SCREEN-SAVER" missing` — 15 linhas no log
por arranque; (b) **não funciona** — o input via XWayland não chega a
janelas nativas.

**Correção.** Novo `core/screeninput.py` — a camada de entrada do projecto
(`press`, `hotkey`, `write`, `click`, `size`), que sabe que sessão é esta e
usa a ferramenta certa. Os três plugins foram corrigidos **na origem**
(`Plugins_Extras/`), como manda a regra: corrigir a cópia seria perdido na
reinstalação. `chat_takeover` também foi migrado (o `except
pyautogui.FailSafeException` virou `except Failsafe`, exposto pela nova
camada).

### 5.6 A janela chamava-se "python3"

O compositor via `class=python3` e o `StartupWMClass` da entrada de desktop
apontava para um nome que nada usava — o ícone do lançador nunca se
acendia.

**A correcção certa só apareceu depois de medir.** Três tentativas, e só a
terceira funciona sem efeitos secundários:

| Tentativa | Resultado |
|---|---|
| `QCoreApplication.setApplicationName("jarvis-marklx")` antes do `QApplication` | **não muda o `app_id`** — a janela continua "python3" |
| `QGuiApplication.setDesktopFileName("jarvis-marklx")` depois do `QApplication` | muda o `app_id`, mas a ligação ao compositor já está aberta: o portal reclama *"Connection already associated with an application ID"* |
| **o executável com o nome certo** | **funciona, e sem aviso nenhum** |

O que está por trás disto: no Wayland, o compositor mostra a janela sob o
*application id* que o cliente declara, e o Qt deriva esse id do **nome do
ficheiro do executável**, sem o último sufixo. `python3.13` chega ao
compositor como "python3"; um executador chamado `jarvis-marklx` chega
como "jarvis-marklx".

**Correcção.** O instalador cria um **hard link** do interpretador com o
nome da aplicação (`venv/bin/jarvis-marklx`) e o launcher corre esse. É um
hard link e não um symlink porque o kernel resolve o symlink — o
`/proc/self/exe` e portanto o nome que o compositor lê continuariam a ser os
antigos. `ui.py:_identify_app()` continua a definir `applicationName`,
`displayName` e `organizationName` antes do `QApplication` existir, porque
esses são o que o `WM_CLASS` do X11 e a barra de tarefas lêem.

**Comprovado:** `class=jarvis-marklx`, `xwayland: 0`, zero avisos do portal.

### 5.7 O log só aparecia quando a app saía

O Python bloqueia a saída num ficheiro. `marklx.sh` passa agora `-u`, e o
log é escrito em `~/.local/share/JARVIS-MarkLX/marklx.log` em tempo real.

**Acrescentado:** o log era *acumulado* — um traceback de três sessões atrás
ficava no topo do ficheiro e parecia que o assistente estava partido. Cada
arranque move o log anterior para `marklx.log.1` e começa um log novo.

### 5.8 A detecção de presença perguntava ao X11

`core/presence.py` usava `XScreenSaverQueryInfo` — a extensão do ecrã de
bloqueio do XWayland, que numa sessão Wayland não diz nada de verdade
(mede só os clientes X) e, ao ser perguntada, imprimia o aviso do Xlib.

**Correção.** Numa sessão Wayland a pergunta vai ao **systemd**
(`IdleHint`), que vê a *seat* a sério; o momento em que a resposta muda é
guardado e o tempo contado a partir daí.

### 5.9 A instalação podia destruir os dados do utilizador

Três problemas no `tools/install_marklx.py`:

1. **Reinstalar por cima de uma app a correr.** A pasta é movida de lado, a
   app que estava a correr continua a escrever `config/api_keys.json` e
   `memory/long_term.json` **na pasta antiga** — e as escritas ficam lá. A
   chave e a memória desaparecem. Agora a instalação **recusa** e diz como
   parar a app.
2. **As cópias de reserva acumulavam** (1,3 GB). Agora são podadas, e as
   duas mais recentes ficam.
3. **Duas instâncias**: dois microfones, duas filas de memória. O
   launcher tira um `flock`; a segunda arranca diz "já está a correr" e sai.

Mais: `--check` (verificar sem mudar nada), log em tempo real, desinstalador
que **move** as pastas de lado em vez de as apagar, e `diagnostico.sh` que
passou a dizer o que está instalado, o estado do autostart, as ferramentas da
sessão e quantos plugins há.

### 5.10 O ambiente virtual vivia emprestado à outra aplicação

O `venv` do MARK LX apontava para o CPython portátil que o **JARVIS
CyberBot** traz no seu folder (`~/.local/share/JARVIS-CyberBot/python/…`).
Nada se misturava — são pastas separadas — mas era um **empréstimo**: no dia
em que o CyberBot fosse desinstalado, o `pyvenv.cfg` apontava para um
directório que já não existia, e o MARK LX deixava de encontrar a sua
biblioteca padrão.

**Correção.** O instalador copia o runtime para
`~/.local/share/JARVIS-MarkLX/python/` e reescreve o `home` do `pyvenv.cfg`
para a cópia. O CyberBot é só **lido** — nada dele é movido, editado ou
removido. O `--check` confirma agora que o ambiente está de pé sobre o
runtime desta instalação.

### 5.11 O fim de uma sessão do modelo despejava 60 linhas de traceback

A API Live fecha a sessão quando o tempo dela acaba: manda um `GoAway` e o
código `1008`. O `websockets` queixa-se de que o cliente "não fechou a
ligação" e o `genai` embrulha isso num `APIError`. A app **reconecta logo a
seguir** e continua a conversa — mas despejava o traceback inteiro duas
vezes (uma no receptor, outra no `TaskGroup`).

Um traceback para algo que acontece de dez em dez minutos ensina o leitor a
ignorar tracebacks — e os que importam passam a ser ignorados também.

**Correção.** `main.py:_is_server_closed_session()` reconhece o caso
(fim de sessão do servidor) e o regista em **uma linha**; o resto continua
com traceback. O `except` genérico continua a tratar tudo o resto.

### 5.12 O log do validador tratava a trava de instância como falha

`tools/validate_wayland.py` arrancava a app instalada para a testar. Com a
app já a correr, a trava de instância única faz o launcher dizer "já está a
correr" e sair — o que é o guarda-corpo a **funcionar**, não uma instalação
partida. O validador contava isso como falha.

**Correção.** O validador reconhece a recusa, verifica a app que **já está a
correr** (janela e pintura) e não a desliga — ela não foi quem a arrancou.
Com a app parada, o ciclo completo continua a ser testado (17/17).

### 5.13 Duas funcionalidades que estavam adormecidas

Duas funcionalidades ligadas por omissão nunca funcionaram nesta máquina.

**A voiceprint.** O modelo de 29 MB estava em `models/voice/`, mas o runtime
que o lê (`onnxruntime`) estava na lista de extras opcionais — e não instalado
na instalação viva. O registo dizia `[VoiceID] model could not be loaded`, e
como o `load()` só registava **falhas**, o sucesso e o "nunca tentado" eram
indistinguíveis.

**O idioma do texto escrito.** `core/language.py` identifica a língua de uma
mensagem escrita com `py3langid` — é o **terceiro degrau** da escada de idiomas
— mas `py3langid` não estava em `requirements.txt`. A dependência inteira
faltava: um degrau da escada que não existia.

**Correcção.** `onnxruntime` (27 MB) e `py3langid` (4,5 MB) passaram a
dependências normais. A justificação é a mesma que o próprio ficheiro já
dava para os outros extras tentados: *"uma funcionalidade que nada faz em
silêncio é pior do que uma instalação um pouco mais longa"* — e um modelo de
29 MB sem nada para o correr é peso morto.

**Um defeito que só apareceu com o pacote instalado:** `core/language.py` tinha
**duas** funções chamadas `warm()`. A segunda — que constrói a lista de nomes
de idioma — **substituía** a primeira, que carregava o identificador. O modelo
de 75 MB nunca era carregado ao arranque, e cada mensagem escrita pagava o
preço de o carregar a meio da conversa. A primeira passou a chamar-se
`_warm_identifier()`.

**Comprovado:** `[VoiceID] model ready` no log da app viva; voiceprint de 512
dimensões com norma 1,0 em 52 ms para 3 s de áudio; detector a responder `pt`
a "bom dia, como estas tu hoje?".

---

## 6. Validação real no Wayland (17/17)

`tools/validate_wayland.py` — novo — não substitui testes unitários: faz as
perguntas que um teste unitário não pode fazer.

```
✓ session: wayland (XDG_SESSION_TYPE='wayland')
✓ capture: the screen can be captured
✓ input: the keyboard and pointer can be driven
✓ windows: windows can be listed and focused
✓ capture: 6813709 bytes, 4800x1620, 249 tones (2.63s)
✓ capture-content: the picture has real content (tones 0–255)
✓ move_cursor: the compositor accepted the move ((2288, 278) → (1400, 400))
✓ move_cursor-exact: the pointer is exactly at (1400, 400)
✓ focus: the front window is 'MARKLX-VALIDATION'
✓ clicking-target: the pointer is at (2216, 206), the button is at (2216, 206)
✓ input-window: mapped, 1100x734, the compositor put it at 1666,149
✓ typing: wtype delivered 'MARKLX-OK' into the field
✓ clicking: the button was pressed 1 time(s)
✓ app-starts: the app is running
✓ app-window: the window 'JARVIS — MARK LX' is mapped at 1690,173 (1100x734)
✓ app-painted: the window area holds 98311 colours
✓ app-stops: the app stopped when asked
```

E, com a app já a correr, o validador diz o que a trava de instância faz:

```
✓ app-starts: the app was already running and the launcher refused a
              second start — the single-instance lock works
· app-stops: the app that was already running was left alone
```

A validação abre uma janela sua, confirma que o foco é **dela** (e não
tipa nada se não for), escreve nela com `wtype`, move o ponteiro com
`hyprctl` e clica com `ydotool`. Não toca em nenhum documento, chave ou
janela do utilizador.

**Uma lição registada no código:** o `mapToGlobal()` do Qt **não** serve
para saber onde está uma janela no Wayland — mediu (1280, 0) enquanto o
compositor a tinha em (2245, 27). A única autoridade é o compositor.

---

## 7. Auditoria REA da instalação

`mcp__rea__audit_release_exposure ~/.local/share/JARVIS-MarkLX/app`

| | |
|---|---|
| **exposed** | **0** |
| not_observed | 2 (payload extraível, companheiros de debug) |
| unknown | 7 (source maps, fuses de Electron, marcadores de credencial) |
| not_assessed | 1 (manifesto Android — não se aplica) |
| verificações inaplicáveis | 5 (Go, Rust, hardening nativo, Mach-O) |

`text.credential_markers`: 204 membros vasculhados, **0 ocorrências** — a
chave do Gemini e os dados privados não saem na instalação.

---

## 8. Testes

**1007 asserções, 0 falhas, 15 suítes**

| Suíte | | Suíte | |
|---|---|---|---|
| `core/_mark60_tests.py` | 47 | `core/_plugins_tests.py` | 286 |
| `core/_mark59_tests.py` | 51 | `core/_language_tests.py` | 89 |
| `core/_aec_tests.py` | 22 | `core/_resample_tests.py` | 15 |
| `core/_clap_tests.py` | 26 | **`core/_install_tests.py`** | **37** *(novo)* |
| `core/_habits_tests.py` | 29 | `core/_voice_tests.py` | 83 |
| `core/_reverse_tests.py` | 63 | `core/_code_checks_tests.py` | 38 |
| `core/_release_files_tests.py` | 48 | `core/_wayland_tests.py` | 48 |
| `providers/_tests.py` | 125 | | |

> `core/_clap_tests.py` e `providers/_tests.py` correm como módulo
> (`python -m core._clap_tests`), não como caminho de ficheiro.

`core/_install_tests.py` cobre o instalador — que é a peça que toca o
computador **fora** da sua própria pasta: a guarda contra a app a correr, a
poda das cópias (que nunca pode levar a mais recente), a cópia do runtime,
o hard link que dá o nome ao executador, o hard link que **não** pode ser um
symlink, e a sobrevivência dos dados do utilizador numa actualização.

`core/_voice_tests.py` e `core/_language_tests.py` passaram a ler as coisas
reais: o modelo ONNX de 29 MB (512 dimensões, norma 1,0, 52 ms para 3 s) e o
identificador de idioma em frases de português, inglês, espanhol, francês
e alemão — e a dizer que duas palavras **não** são uma língua.

---

## 9. O que ficou por fazer

| Item | Porquê |
|---|---|
| `omniroute_github_skills_search` sem scope `read:skills` | as skills da comunidade têm de ser buscadas por `web_search`. |
| `JarvisUI` sem `request_say` | `upload_video` faz o carregamento dentro da ferramenta; Recommended, não é defeito. |
| `netflix_control_v2` continua em `pyautogui` | é um plugin de **Windows** (UIA/`pywinauto`) e importa o `pyautogui` só quando corre — já não polui o arranque. |
| `core/_screenview_tests.py` | não existe suíte própria para o `screenview` (3192 linhas). Vale a pena criar. |

> `onnxruntime` e `py3langid` saíram desta lista: passaram a dependências
> normais e estão instaladas e a funcionar na app viva (§5.13).

### 9.1 Como está a instalação agora

```
~/.local/share/JARVIS-MarkLX/
├── app/                      a cópia limpa do projecto (308 ficheiros)
├── venv/                     o ambiente, sobre o runtime desta instalação
│   └── bin/jarvis-marklx     o interpretador com o nome da app (hard link)
├── python/                   o runtime COPIADO (o CyberBot é só lido)
├── autostart/                a entrada de autostart, desligada por omissão
├── marklx.sh                 o launcher (flock, log rotacionado)
├── diagnostico.sh            o que está instalado e o que funciona
├── desinstalar.sh            remove, movendo de lado
├── inicio-automatico.sh      liga / desliga / estado do arranque automático
├── marklx.log                o log desta sessão
└── marklx.log.1              o log da sessão anterior
```

`~/.local/share/applications/jarvis-marklx.desktop` — `StartupWMClass=jarvis-marklx`,
o mesmo nome que a janela leva no compositor.
**Sem** entrada em `~/.config/autostart/`: o arranque automático está
desligado.

---

## 10. Como repetir

```bash
cd /home/b0yz4kr14/Projects/JARVIS/Mark60

# a validação real (inclui arrancar a app)
.venv/bin/python tools/validate_wayland.py

# a instalação
.venv/bin/python tools/install_marklx.py --dry-run   # ver o que faria
.venv/bin/python tools/install_marklx.py              # instalar
.venv/bin/python tools/install_marklx.py --check      # só verificar
~/.local/share/JARVIS-MarkLX/diagnostico.sh           # o que está instalado

# os testes (15 suítes, 990 asserções)
for t in core/_mark60_tests.py core/_mark59_tests.py core/_aec_tests.py \
         core/_habits_tests.py core/_voice_tests.py core/_reverse_tests.py \
         core/_code_checks_tests.py core/_release_files_tests.py \
         core/_wayland_tests.py core/_plugins_tests.py core/_language_tests.py \
         core/_resample_tests.py core/_install_tests.py; do
    .venv/bin/python "$t" | tail -1
done
.venv/bin/python -m core._clap_tests | tail -1
.venv/bin/python -m providers._tests | tail -1

# o log da app, em tempo real
tail -f ~/.local/share/JARVIS-MarkLX/marklx.log
```

**Para o utilizador:** a app arranca com o ícone no menu (Utilitários) ou
com `~/.local/share/JARVIS-MarkLX/marklx.sh`. O arranque automático está
**desligado** — `~/.local/share/JARVIS-MarkLX/inicio-automatico.sh ligar`
liga-o. O JARVIS CyberBot não foi tocado.
