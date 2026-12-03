# Plugins do `Plugins_Extras/` — arquitectura, instalação e verificação

**Data:** 2026-12-01
**Origem:** `~/Projects/JARVIS/Mark60/Plugins_Extras/` (26 ficheiros soltos + 15 `.zip`)
**Destino:** `plugins/` no workspace e em `~/.local/share/JARVIS-MarkLX/app/plugins/`

---

## 1. Resumo

| | |
|---|---|
| Plugins instalados | **40** |
| Rejeitados pelo loader do JARVIS | **0** |
| Com `"guarded": True` | **33** |
| Sem `guarded` (não leem dados privados nem agem) | **7** |
| Ficheiros auxiliares instalados (helpers, prefixo `_`) | 23 |
| Erros no smoke harness (40 plugins, thread Qt real) | **0** |
| Avisos Qt do harness (widget criado fora do thread) | **0** |
| Plugins que devolvem `None` em vez de frase | **0** (corrigido 1) |
| Ficheiros deixados de fora, com motivo registado | 2 (`cloud.py`, `reminder.py`) |

A origem de cada plugin está registada em `tools/extras_manifest.json`, que é
o registo de decisões do instalador: `guarded`, `unguarded`, `precedence` e
`skip`. O instalador (`tools/install_plugins.py`) lê esse ficheiro e faz
exatamente o que ele diz — nem mais, nem menos.

---

## 2. Método

Três ferramentas, cada uma a ver um ângulo diferente:

1. **`tools/analyze_plugins.py`** — leitura do AST de cada ficheiro: o dicionário
   `PLUGIN`, a assinatura de `run()`, os imports de primeira e de terceira parte,
   os widgets Qt criados, o uso de `threading`, as chamadas de rede e de
   `subprocess`, e o trabalho feito **no momento do import** (que é o que
   atrasa o arranque).
2. **`core/_smoke_harness.py`** — carrega cada plugin como o JARVIS o carrega
   (`core/plugin_loader`), valida o `PLUGIN` e chama `run()` **numa thread
   auxiliar** enquanto a thread principal corre o event loop do Qt — que é
   exactamente a arranjo da aplicação real. Só esta disposição mostra o defeito
   de um plugin que constrói widgets fora do thread do Qt.
3. **`core/plugin_loader.discover_plugins()`** — o veredicto do loader que o
   próprio JARVIS usa: 40 carregados, 0 rejeitados, 33 guardados.

> **O harness não é uma sandbox.** Ele substitui as chamadas ao modelo, mas
> **não** impede um plugin de agir no computador: durante a verificação, o
> `maps` **abriu um Chromium no Google Maps** com os parâmetros de exemplo.
> A janela ficou aberta e foi fechada à mão. Isto é informação útil por si
> (o plugin age mesmo no desktop) e um aviso: correr o harness executa
> plugins de verdade.

---

## 3. Mapa geral

`G` = `"guarded": True` · `Qt` = importa PyQt6 · `th` = usa `threading` ·
`net` = faz chamadas de rede · `sub` = chama `subprocess`

| Ficheiro | Nome declarado | Origem | Linhas | G | Qt | th | net | sub |
|---|---|---|---:|:--:|:--:|:--:|:--:|:--:|
| `aircraft_report.py` | aircraft_report | solto | 1238 | ✔ | QtCore | ✔ | ✔ | |
| `build_guide.py` | build_guide | *Build Diagram.zip* | 1767 | ✔ | | ✔ | | ✔ |
| `calendar_control.py` | calendar_control | solto | 242 | ✔ | | | | |
| `calorie_counter.py` | calorie_counter | solto | 255 | ✔ | | ✔ | | |
| `chat_takeover.py` | chat_takeover | solto | 732 | ✔ | | ✔ | | |
| `cloud_agent.py` | cloud_agent | *Hostinger VPS.zip* | 1120 | ✔ | QtCore | ✔ | | ✔ |
| `crypto_agentv2.py` | **coingecko_crypto** | solto | 34 | | | | ✔ | |
| `discord_contact_hardened.py` | discord_contact | solto | 340 | ✔ | | | | ✔ |
| `disk_map.py` | disk_map | *Disk Map.zip* | 208 | ✔ | | | | |
| `document_review.py` | document_review | solto | 257 | | | | | |
| `excel_writer.py` | excel_writer | solto | 236 | ✔ | | | | |
| `face_lock.py` | face_lock | *Face Lock.zip* | 587 | ✔ | | ✔ | | |
| `fridge_chef.py` | fridge_chef | *Fridge to Dinner.zip* | 355 | ✔ | | | | ✔ |
| `game_updater.py` | game_updater | solto | 2516 | ✔ | | ✔ | ✔ | ✔ |
| `gesture_control.py` | gesture_control | *Shape Studio.zip* | 377 | ✔ | | ✔ | | |
| `gmail_control.py` | gmail_control | solto | 243 | ✔ | | | | |
| `gods_eye.py` | gods_eye | solto | 1002 | ✔ | PyQt6 | | ✔ | ✔ |
| `holo_desk.py` | holo_desk | *Shape Studio.zip* | 485 | ✔ | | ✔ | | |
| `home_assistant.py` | home_assistant | solto | 329 | ✔ | | | | |
| `jarvis_reminder_v3.py` | jarvis_reminder | solto | 275 | ✔ | | ✔ | | ✔ |
| `maps.py` | maps | *Maps.zip* | 861 | ✔ | | ✔ | ✔ | |
| `navegador.py` | navegador | solto | 392 | ✔ | | | | |
| `netflix_control_v2.py` | netflix_control | solto | 3090 | ✔ | | ✔ | | ✔ |
| `network_radar.py` | network_radar | *Network Radar.zip* | 429 | ✔ | | ✔ | | |
| `obsidian_vault.py` | obsidian_vault | solto | 688 | ✔ | | | | ✔ |
| `planet_watch.py` | planet_watch | *3D Earth Overview.zip* | 3724 | ✔ | | ✔ | ✔ | ✔ |
| `printer_control.py` | printer_control | *3D Printer Control.zip* | 1171 | ✔ | | ✔ | | ✔ |
| `quiz.py` | quiz | solto | 326 | | | | | |
| `shape_studio.py` | shape_studio | *Shape Studio.zip* | 220 | ✔ | | | | |
| `shopping_list.py` | shopping_list | solto | 264 | | | | | |
| `smart_home.py` | smart_home | *Smart Home.zip* | 646 | ✔ | | ✔ | ✔ | ✔ |
| `spaced_repetition.py` | spaced_repetition | solto | 304 | | | ✔ | | |
| `spotify_music.py` | spotify_music | solto | 99 | ✔ | | | | |
| `telegram_remote.py` | telegram_remote | solto | 1994 | ✔ | | ✔ | | |
| `upload_video.py` | upload_video | solto | 390 | ✔ | | ✔ | | |
| `visual_panel.py` | **show_visual** | *Visual Panel.zip* | 201 | | | | | |
| `water_reminder.py` | water_reminder | solto | 251 | | | ✔ | | |
| `whatsapp_call.py` | whatsapp_call | solto | 363 | ✔ | | ✔ | | |
| `whatsapp_guard.py` | whatsapp_guard | solto | 1461 | ✔ | QtCore/QtWidgets | ✔ | | |
| `youtube_video.py` | youtube_video | solto | 654 | ✔ | | | ✔ | ✔ |

> **O nome declarado não é o nome do ficheiro.** `crypto_agentv2.py` declara
> `coingecko_crypto` e `visual_panel.py` declara `show_visual`. O `guarded`
> foi aplicado **pelo nome declarado** — se fosse pelo nome do ficheiro, ambos
> ficariam por guardar. A mesma regra está em `core/voiceid.py` e em
> `actions/persona.py`.

---

## 4. Arquitectura por domínio

### 4.1 Painéis ao vivo e"Right-side" — `disk_map`, `network_radar`, `shape_studio`, `gesture_control`, `holo_desk`, `gods_eye`, `planet_watch`

A família mais pesada do conjunto — **9 500 linhas** só entre `planet_watch`
(3 724) e `gods_eye` (1 002). A arquitectura é consistente em toda a família:

```
plugin (o que o modelo chama)        ← só o `PLUGIN` e o `run()`
  └── _<família>_core.py             ← a lógica, os dados, o trabalho pesado
        └── _<família>_view.py       ← o desenho (Qt), chamado pelo core
```

O `core` é quem manda; a vista é quem desenha. Três das vistas
(`_live_panels_core`, `_planet_view`, `_gods_eye_view`) criam widgets Qt — e é
aí que a regra do `AGENTS.md` costuma ser violada. **Não é violada aqui**: os
painéis levam o trabalho para o thread do Qt com `_gui()`/`_on_gui_thread()`,
e o smoke harness confirma — **0 avisos Qt** em 40 plugins com o event loop do
Qt a correr.

- `disk_map` (208 l.) — desenha a árvore do disco. Usa `_disk_map_core` +
  `_live_panels_core`. Lê o sistema de ficheiros da pessoa → **guardado**.
- `network_radar` (429 l.) — dispositivos na rede local. `_network_radar_core` +
  `_live_panels_core`. Rede da pessoa → **guardado**.
- `shape_studio` (220 l.) — modelação 3D e preparação para impressão.
- `gesture_control` (377 l.) — câmara + gestos que controlam o computador. Usa
  `_hands` (mãos detectadas) e `actions/` para o movimento do rato. Age no
  computador → **guardado**.
- `holo_desk` (485 l.) — câmara em ecrã inteiro com painéis. `_holo_desk_core`.
- `gods_eye` (1 002 l.) — globo OSINT com token próprio. É o único plugin que
  importa `PyQt6` (o topo do pacote, para `QtCore`), **não** `QtWidgets`: não
  constrói widgets, usa só sinais. Rede externa → **guardado**.
- `planet_watch` (3 724 l.) — satélites, ISS, passageiros, efemérides. Depende
  de `sgp4` e `babel` (já em `requirements.txt`) e de `_planet_live`/`_planet_view`.
  Lê a localização da pessoa → **guardado**. Configurado para
  "Sete Lagoas, Minas Gerais, Brasil".

### 4.2 Mensagens e chamadas — `discord_contact`, `whatsapp_call`, `whatsapp_guard`, `telegram_remote`, `gmail_control`, `calendar_control`, `chat_takeover`, `navegador`

O grupo que mais toca em dados privados, e por isso o que mais `guarded` tem.

- `discord_contact` (`discord_contact_hardened.py`, 340 l.) — envia mensagens e
  faz chamadas por automação de teclado. `pywinauto`/`comtypes` só existem no
  Windows → no Linux diz o que falta e para. **Guardado.**
- `whatsapp_call` (363 l.) — liga contactos. Usa `_whatsapp_core`, que precisa
  de `comtypes`/`pywinauto` (Windows) ou `AppKit` (macOS). **Guardado.**
- `whatsapp_guard` (1 461 l.) — atende chamadas a entrar e fala com o chamador.
  É o único plugin que importa `PyQt6.QtWidgets` — e usa-o **só** para o
  `moveToThread`, isto é, para levar um sinal ao thread do Qt. Não constrói
  widgets. `comtypes`/`pycaw` só no Windows. **Guardado.**
- `telegram_remote` (1 994 l.) — controlo remoto por Telegram, com capturas de
  ecrã. `requests` + `memory/` + `plugins/`. **Guardado.**
- `gmail_control` (243 l.) — lê e envia email. Depende do OAuth em
  `plugins/_google_core.py`; sem credenciais diz isso ao utilizador.
  **Guardado.**
- `calendar_control` (242 l.) — agenda do Google. Mesmo `_google_core`.
  **Guardado.**
- `chat_takeover` (732 l.) — lê a conversa visível no ecrã e **responde a
  pessoas**. É o plugin que mais toca a vida de terceiros: lê mensagens e
  escreve em nome do dono. **Guardado, e é o caso mais forte desse flag.**
- `navegador` (392 l.) — abre o navegador com escudos Brave. Age no computador
  → **guardado**.

### 4.3 Visão, câmara e Multimédia — `face_lock`, `fridge_chef`, `calorie_counter`, `upload_video`, `youtube_video`, `build_guide`

- `face_lock` (587 l.) — biometria facial pela câmara (`_face_lock_core`,
  `numpy`). O modelo só entra em acção depois de o rosto ser reconhecido.
  **Guardado.**
- `fridge_chef` (355 l.) — câmara + receitas. Usa `_snapshot` e passa a
  linguagem da receita ao Gemini pela `core.language` — que, com a escolha
  pt-BR activa, pede "Portuguese (Brazil)". **Guardado.**
- `calorie_counter` (255 l.) — câmara + `cv2` + Gemini. **Guardado.**
- `upload_video` (390 l.) — carrega o vídeo do Desktop para o YouTube por
  automação de navegador (Opera GX). `pyautogui` + `pyperclip`.
  **Guardado.**
- `youtube_video` (654 l.) — controla o YouTube no navegador, extrai
  transcrições (`youtube-transcript-api`), sintetiza. **Guardado.**
- `build_guide` (1 767 l.) — diagramas e guias a partir de uma foto ou de uma
  pesquisa. `_build_diagram`, `ddgs`, `numpy`, `mss`. **Guardado.**

### 4.4 Casa, Rotinas e Automação — `home_assistant`, `smart_home`, `obsidian_vault`, `game_updater`, `printer_control`, `jarvis_reminder`

- `home_assistant` (329 l.) — dispositivos Tuya (`tinytuya`). **Guardado.**
- `smart_home` (646 l.) — o mesmo, mais recente e mais completo (do *Smart Home.zip*):
  inclui HTTP directo e `b.run` (subprocess). **Guardado.**
- `obsidian_vault` (688 l.) — lê e escreve notas do vault. Lê a vida privada
  → **guardado.**
- `game_updater` (2 516 l.) — instala e actualiza jogos; **pode desligar a
  máquina** (`shutdown_when_done`). `pywinauto`/`comtypes` só no Windows.
  **Guardado.**
- `printer_control` (1 171 l.) — a impressora 3D física (do *3D Printer
  Control.zip*, versão mais recente e completa). MQTT (`paho-mqtt`).
  **Guardado.**
- `jarvis_reminder_v3.py` (275 l.) — lembretes persistentes, com worker
  próprio e `systemd`/`at`/`schtasks` conforme o sistema. **Guardado.**

### 4.5 Nuvem e delegação — `cloud_agent`

`cloud_agent` (1 120 l., do *Hostinger VPS.zip*) é o plugin que liga o MARK LX
ao corpo na nuvem do utilizador: **delega** trabalho longo (investigação,
relatórios) para um servidor próprio, e traz de volta **lembretes
repetitivos** e o **briefing** do telefone. Tem a maior superfície de
parâmetros do conjunto (21) — é uma API, não um comando.

Dependências resolvidas e verificadas uma a uma antes de o instalar:
`core/cloud.py`, `core/confirm.py`, `core/outcome.py`,
`actions/background_monitor.py`, `actions/reminder.py`,
`plugins/_telegram_ops.py`, `memory/config_manager.py`, `memory/memory_manager.py`
— todas existem no MARK LX. É o único plugin que importa `actions/` **e**
`core/` **e** `plugins/`.

Sem código de emparelhamento, responde exactamente o que se espera:
*"Sir, the cloud link failed: No pairing code yet — settings → CLOUD AGENT."*

**Guardado** — envia trabalho do utilizador para um servidor e traz resultados
de volta.

### 4.6 Os que não são guardados — e porquê

| Plugin | Motivo |
|---|---|
| `crypto_agentv2` (`coingecko_crypto`) | Preços públicos de criptomonia. Não lê nada de ninguém. |
| `document_review` | Mostra um documento **já escolhido** no ecrã; não o lê nem o envia. |
| `quiz` | Mostra um questionário. Não toca em dados. |
| `shopping_list` | Lista de compras local. Não sai da máquina. |
| `spaced_repetition` | Flashcards locais. |
| `visual_panel` (`show_visual`) | Mostra conteúdo no HUD. Não age. |
| `water_reminder` | Lembretes de água, locais. |

---

## 5. Defeitos encontrados e corrigidos

### 5.1 `upload_video` devolvia `None` — corrigido

O `run()` do `upload_video` tem dois caminhos. No caminho **bloqueante**
(devolve a frase final) está tudo bem. No caminho **de duas fases** — o que
existe para o assistente falar de imediato enquanto o carregamento continua
numa thread — a função **chegava ao fim sem `return`**. O plugin devolvia
`None` ao loop de ferramentas.

O ficheiro foi corrigido **na origem** (`Plugins_Extras/upload_video.py`), não
em `plugins/`: o instalador copia por cima, e uma correcção feita só no destino
desaparecia na próxima instalação. A correcção é o `return` que falta, com a
frase que o modelo diz ao utilizador.

> Nota de arquitectura: o caminho de duas fases só é alcançado se o `player`
> tiver `request_say`. **O `JarvisUI` não tem esse método** — só `start_speaking`
> e `stop_speaking`. Ou seja, hoje o `upload_video` entra sempre no caminho
> bloqueante e faz o carregamento inteiro dentro da ferramenta, o que segura a
> conversa durante minutos. Isto está registado como **recomendação**, não
> como defeito corrigido: dar um canal de fala ao `player` é uma mudança de
> arquitectura do núcleo, não uma correcção de plugin.

### 5.2 `cloud_agent` estava no manifesto mas não era instalado — corrigido

O `tools/extras_manifest.json` listava `Hostinger VPS/cloud_agent.py` na secção
`skip` com a nota *"Instalado — é o plugin 'cloud_agent'"*. A nota e a regra
contradiziam-se, e a regra ganhava: o ficheiro era apagado da lista de
instalação. O plugin **não** estava instalado, e a suíte `core/_plugins_tests.py`
apanhou-o (o check *"the loader sees the guarded plugins"* falhava com
`['cloud_agent']`).

Corrigido o manifesto: `skip` passa a conter **só** `cloud.py` e `reminder.py`,
com os motivos correctos:

- **`cloud.py`** (145 KB) — é o motor do agente de nuvem, **não** tem `PLUGIN`.
  Duplicaria o `core/cloud.py` que o MARK LX já traz. Fora.
- **`reminder.py`** (414 l.) — módulo auxiliar **sem `PLUGIN`** e que ninguém
  importa (o `cloud_agent` usa o `actions/reminder.py` do MARK LX). Fora, para
  não ser rejeitado pelo loader.

### 5.3 Falso positivo do scanner de dependências — anotado

O analisador estático acusa `build_guide.py` de depender de
`duckduckgo_search`. Não é defeito: o plugin tenta `ddgs` primeiro e só depois
o nome antigo (`build_guide.py:1556-1562`), e o `requirements.txt` declara
`ddgs>=9,<10` — o sucessor mantido. `ddgs 9.16.1` está instalado nos dois
ambientes.

---

## 6. Dependências em falta por plataforma

Nenhuma é bloqueante: cada plugin usa `try/except` no ponto de uso e **diz o
que falta** em vez de rebentar.

| Dependência | Quem a quer | Onde existe |
|---|---|---|
| `comtypes`, `pywinauto`, `pycaw` | `discord_contact`, `game_updater`, `netflix_control`, `whatsapp_guard`, `_whatsapp_core` | **Só Windows** |
| `winrt` | `_spotify_music_core` | **Só Windows** |
| `AppKit`, `ApplicationServices` | `_whatsapp_core` | **Só macOS** |

No Linux, `requirements.txt` salta automaticamente estas linhas
(`sys_platform == "win32"`). São, por desenho, plugins de outra plataforma —
nenhum é inútil no Linux, apenas menos capaz.

---

## 7. Riscos que continuam abertos

| # | Risco | Gravidade | Onde |
|---|---|---|---|
| 1 | `upload_video` faz o carregamento **dentro** da ferramenta (não há `player.request_say`), e bloqueia a conversa | média | `plugins/upload_video.py:312-324` |
| 2 | `game_updater` pode **desligar a máquina** (`shutdown_when_done`) — está `guarded`, mas a confirmação de voz depende do `voiceid` | alta por definição | `plugins/game_updater.py` |
| 3 | `chat_takeover` **responde a pessoas** em nome do dono | alta por definição | `plugins/chat_takeover.py` |
| 4 | `cloud_agent` envia trabalho do utilizador para um servidor externo | média | `plugins/cloud_agent.py` |
| 5 | `py3langid` **não está** em `requirements.txt` — a detecção de idioma de texto escrito não funciona. Inofensivo com `speaking_language=pt-BR` (a escolha explícita curto-circuita o identificador), mas é uma dependência morta | baixa | `requirements.txt`, `core/language.py:83` |
| 6 | `netflix_control` (3 090 l.) e `planet_watch` (3 724 l.) são enormes e parametricamente densos: quanto mais parâmetros, mais fácil o modelo passar o valor errado | média | ambos |
| 7 | O smoke harness **não é uma sandbox** — plugins que agem no desktop agem mesmo (o `maps` abriu um browser) | média | `core/_smoke_harness.py` |

---

## 8. Como repetir a verificação

```bash
cd ~/Projects/JARVIS/Mark60

# 1. instalar (idempotente) e validar
.venv/bin/python tools/install_plugins.py
.venv/bin/python tools/install_plugins.py --check

# 2. suíte própria dos plugins
.venv/bin/python core/_plugins_tests.py

# 3. smoke harness: os 40 plugins num thread de trabalho com event loop Qt
SPEC=$(.venv/bin/python -c "
import json, glob, os
print(json.dumps({'imports': [], 'plugins': sorted(
    'plugins/' + os.path.basename(p) for p in glob.glob('plugins/*.py')
    if not os.path.basename(p).startswith('_'))}))")
timeout 900 .venv/bin/python core/_smoke_harness.py "$PWD" "$SPEC" > /tmp/smoke.json

# 4. a instalação real
.venv/bin/python tools/install_plugins.py --target ~/.local/share/JARVIS-MarkLX/app/plugins
```

O veredicto do harness é a linha `@@REPORT@@` do fim: `"plugins"` com 40
entradas, cada uma com `error: ""` e `warnings: []`.

---

## 9. Ficheiros que sustentam isto

| Ficheiro | O que faz |
|---|---|
| `tools/extras_manifest.json` | Registo de decisão: `guarded`, `unguarded`, `precedence`, `skip`, notas |
| `tools/install_plugins.py` | Instala a partir do manifesto, aplica o `guarded` **pelo nome declarado**, valida |
| `tools/analyze_plugins.py` | Análise de arquitectura por AST |
| `core/_plugins_tests.py` | 286 checks sobre o manifesto, o loader, as precedências e as dependências |
| `core/_smoke_harness.py` | Executa os plugins como a app os executa (thread de trabalho + event loop Qt) |
