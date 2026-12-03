# Resumo executivo

> ## ⚠️ Errata — verificado em 2026-12-01 neste ambiente
>
> A pesquisa abaixo é o ponto de partida. Ao executá-la de verdade contra o
> **REA 7.0.0** e o **Ghidra 12.2** instalados aqui, quatro afirmações do
> texto não se confirmaram. Elas estão anotadas aqui porque o prompt
> operacional deste mesmo documento repete duas delas, e quem o seguir sem
> ler esta nota vai tropeçar no mesmo lugar:
>
> | No texto | O que é verdade em 2026-12-01 |
> |---|---|
> | `npx rea-agents analyze-native-target <bin>` | **Esse comando não existe no REA 7.** A CLI responde `{"code": "COMMAND_NOT_FOUND", "message": "'analyze-native-target' is not a command for 'rea'."}`. Os equivalents são `rea analyze <alvo> --json` (visão geral) e `rea inspect-artifact <alvo> --json` (inspeção). A CLI se chama `rea`; `npx rea-agents` ainda funciona. |
> | `pyhidra.open_program("exemplo.bin")` | No Ghidra 12.2 o módulo chama-se **`pyghidra`** (`pip install pyghidra`); o wheel da PyPI é um launcher que precisa do módulo que vem dentro do Ghidra. E `open_program()` está depreciado em favor de `open_project()` / `program_context()` / `program_loader()`. |
> | `getListing()` no flat API | Não existe mais no `FlatProgramAPI` do 12.2. O caminho é `api.getCurrentProgram().getListing()`; e `decompileFunction()` também sumiu do flat API — a decompilação passa por `ghidra.app.decompiler.DecompInterface`. |
> | "Ghidra headless requer JDK 25" | O **Ghidra** aceita JDK 21+. É o **provedor Ghidra do REA** que exige JDK 64-bit **25+** e Ghidra **12.2+**, e recusa um Ghidra mais antigo **sem dizer onde procurou**. |
>
> Dois achados que o texto não menciona e que mudam a instalação:
> `xdg-desktop-portal-hyprland` é um **serviço D-Bus**, não um programa —
> `command -v` não o encontra, e ele já vem instalado no Omarchy; e o REA
> precisa de `GHIDRA_INSTALL_DIR` e `JAVA_HOME` apontando para as versões
> certas, o que se resolve com o `core/reverse.py` do JARVIS.
>
> O que foi de fato verificado, com os comandos e as saídas, está em
> **[REVERSE_ENGINEERING.md](REVERSE_ENGINEERING.md)**.

Esta pesquisa investiga em profundidade como aprimorar um projeto Python que usa **REA** (Reverse Engineer Anything) e o toolkit **Ghidra**, considerando melhores práticas de engenharia de software e a integração em ambiente Wayland/Hyprland no Omarchy Linux. A análise inclui o repositório REA (arquitetura, código, dependências, issues, releases, plugins), APIs e extensões do Ghidra (scripting, headless, integração Python), práticas modernas em Python (estruturas, tipagem, testes, empacotamento, logging, observabilidade, segurança), aspectos de UI/UX de ferramentas de engenharia reversa, e especificidades do ambiente Wayland/Hyprland/Omarchy (portais, clipboard, captura de tela, atalhos, XWayland, temas, pacotes, manutenção). A partir de fontes primárias (repositórios oficiais, guias, blogs técnicos) identificamos fatos verificados e hipóteses, documentamos limitações/ riscos, comparamos alternativas e propomos uma arquitetura de integração robusta. 

Em seguida, sintetizamos orientações para elaborar um **prompt operacional em Português** para um agente de IA que, rodando na raiz do código, deverá auditar o repositório e ambiente, inferir objetivos a partir dos artefatos existentes (sem assumir requisitos extras), planejar melhorias incrementais (compatíveis com comportamento atual), implementar com testes, validar a integração REA/Ghidra/Wayland/Hyprland/Omarchy, documentar decisões/resultados e reportar resultados sem alegar execuções não feitas.

# REA (Reverse Engineer Anything)

- **Visão geral:** REA é uma ferramenta open-source que fornece um **MCP (Multi-Agent Communicator Protocol) único** para engenharia reversa em diversos alvos (binários nativos, JavaScript/Electron, .NET, Android, tráfego de rede, etc.). Internamente, REA é implementado em Node.js/TypeScript, com CLI (comandos `rea` ou `npx rea-agents`), e conecta agentes de IA a várias ferramentas (decompiladores, analisadores). O design do REA foca em honestidade sobre limites: resultados incluem evidências e limitações explícitas, sem tratar pseudocódigo como código-fonte original.  

- **Estrutura do repositório:** O [repositório oficial](https://github.com/morluto/rea) contém vários arquivos de configuração (npm, tsconfig, vitest, etc.) e pastas de código (não detalhadas aqui). O README destaca que, após instalação, o agente IA pode invocar comandos REA via MCP ou CLI (por exemplo, `rea analyze-javascript-application /caminho`), que executam análise local do alvo e retornam evidências. A instalação registra REA no agente MCP e configura instruções de investigação. 

- **Dependências:** REA depende de **Node.js e npm** (ou Bun) e, para análise nativa, de ferramentas externas: ele não inclui decompiladores, mas invoca Ghidra, Hopper, IDA Pro/Kuna se já instalados. Não baixa cópias piratas – apenas executa o que estiver licenciado localmente. Para JavaScript/ .NET estáticos, não há necessidade de motor nativo. A documentação advoga instalar Ghidra, Hopper e outros conforme alvo. 

- **Extensibilidade e plugins:** REA possui um “skill” de agente MCP e conecta-se a provedores de análise por meio de configurações (ver **Tool catalog**). Por exemplo, o provedor de Ghidra importa o alvo em um banco de dados efêmero do Ghidra. O repositório contém diretórios de **providers**, **tools** e configurações (ex: `ghidra-provider.md`) que definem como cada ferramenta é usada. Há issues e PRs ativas (600+ issues, 520+ PRs) indicando comunidade ativa. O REA inclui suíte de testes (vitest) e guia de contribuição, sugerindo maturidade razoável.

- **Arquitetura geral:** O REA opera como um servidor MCP único gerenciando vários provedores de análise (incluindo Ghidra como um deles). Em resumo, REA fornece uma CLI/skill que desvia comandos (decompilação, análise) para o provedor apropriado. Por exemplo, para análise nativa, seleciona Ghidra/Hopper/IDA e executa headless, colhe pseudocódigo e dados com evidência. Esse padrão de “um MCP para várias ferramentas” contrasta com pontes individuais de Ghidra (GhidraMCP, pyghidra-mcp). 

- **Releases:** O repositório publicou várias releases, mas recomenda-se instalar pela npm (`npx rea-agents`). O README enfatiza obter REA das fontes oficiais (GitHub, rea.tools) e atualizar frequentemente (com `rea update`). O commit final do provider Ghidra em novembro/2026 implica que está ativo até a data atual. 

- **Observações:** O REA é licenciado MIT (código próprio) e depende de terceiros para decompiladores comerciais (Ghidra é gratis, IDA/Hopper pagos). Legalidade: o uso do REA obriga que se tenha direitos sobre o alvo a ser analisado; REA não entrega licenças de ferramentas comerciais. Em termos de risco: REA pressupõe acesso local às ferramentas externas. Se não fornecidas, algumas funcionalidades ficam inativas. A performance de análise (por exemplo, memória) depende do host. 

# Integração com Ghidra

- **APIs e extensões de Ghidra:** Ghidra é um framework NSA escrito em Java. Oferece uma extensa **API Java** para scripting e plugins, e possui modo _headless_ de linha de comando para automação. Tradicionalmente os scripts em Ghidra eram feitos em Jython (Python 2.7 via JVM) ou Java. Há iniciativas para Python 3: **Ghidrathon** permite usar CPython3 integrando no UI e headless; **PyGhidra/Pyhidra** (atual PyGhidra integrado no Ghidra 11.3+) usa JPype para expor a API Ghidra em CPython. Exemplo de Pyhidra: basta `import pyhidra; pyhidra.start(); import ghidra;` para acessar a API, e há funções para importar binários e rodar scripts.

- **Headless e interprocessos:** O **Headless Analyzer** do Ghidra permite análise sem GUI. Em versões recentes, PyGhidra/pyhidra habilitam scripts em Python 3 no modo headless. Há também pontes MCP para Ghidra (p.ex. GhidraMCP, pyghidra-mcp) que abrem um HTTP para controlar Ghidra. Em comparação, REA usa um provedor Ghidra que inicia um processo Java/Ghidra e se comunica internamente (sem HTTP exposto). O provedor documenta que a análise é *efêmera* por padrão (banco de dados descartável), ou pode usar *checkpoint* para persistir metadados entre execuções.

- **Segurança e limites:** Ghidra em headless deve ser iniciado dentro de configuração segura (Java args, classes, sem abrir UI). O provedor do REA indica limites de payload (`16 MiB` por requisição). Um dado crítico: o REA não altera bytes executáveis originais (modo read-only), e registra diagnósticos (sinais SIGKILL, OOM), permitindo rastrear falhas. Em Python com Pyhidra, é preciso atentar que a API expõe o Ghidra original, então cuidado com arquivos temporários (ex: `GHIDRA_PROJECT`).

- **Ferramentas auxiliares:** Além do Ghidra padrão, há extensões úteis:
  - **Ghidrathon**: usa CPython3 dentro do UI/headless (levanta intérprete Python 3 real em vez de Jython), permitindo usar pacotes Python comuns (ex.: `unicorn` para emulação) diretamente na análise.
  - **Pyhidra**: biblioteca Python que configura facilmente o Ghidra headless e mapeia a API. Fornece `open_program()`, `run_script()`, etc. (exemplo de uso: importar um binário e iterar seu pseudocódigo).

- **Integração REA/Ghidra:** O Ghidra provedor do REA (ghidra-provider.md) explica como REA invoca Ghidra: importe o alvo num projeto temporário, execute análise, colete pseudocódigo, nomes, comentários. Como REA é um MCP, o ideal é manter Ghidra instalado e configurado, e permitir que REA use-o. Para um projeto Python, pode-se optar por usar REA para análise nativa (invocando a CLI ou MCP) ou integrar diretamente via Pyhidra se precisar de controle fino. Em qualquer caso, respeitar os requisitos de plataforma: no Linux, Ghidra headless requer `ps` compatível com procps (para controlar processos).

# Boas práticas de engenharia Python

- **Estrutura do projeto:** Separe o código-fonte em diretórios (`src/` ou pacote), com `README.md`, `pyproject.toml` (ou `setup.py`), `.gitignore`, e testes em `tests/`. Prefira o layout recomendado (p.e. PEP 621/`[project]` no `pyproject.toml` com `build-system`) para empacotamento moderno. Mantenha configuração separada (ambientes virtuais, variáveis de ambiente), e use virtualenv ou tools como Pipenv/Poetry para dependências. 

- **Estilo e tipagem:** Siga **PEP 8** (indentação 4 espaços, nomes `snake_case`, limite de linha ~79-100), com ferramentas de lint/format (`ruff`, `black`, `flake8`). Utilize **type hints** estáticos (mypy, Pyright) em funções e variáveis importantes para documentação e checagem precoce. Variáveis e funções claras e curtas, funções pequenas e focadas. Use docstrings para **documentar** módulos, classes e funções (e.g. Sphinx ou MkDocs para documentação HTML). 

- **Qualidade e testes:** Implemente **testes unitários e de integração** com `pytest` (ou similar), cobrindo casos críticos de lógica. Mantenha cobertura de teste alta e use CI (GitHub Actions, etc.) para executar testes em cada commit. Use gerenciadores de tarefas (`tox`, `nox`) ou scripts para testar em várias versões de Python e ambientes. Empregue *linters* (pylint, ruff) e *type checkers* (mypy) no CI. Inclua **checklist de segurança** estático (bandit, safety) para dependências vulneráveis. 

- **Segurança:** Sanitize entradas, evite *eval*, use bibliotecas seguras. Atualize dependências regularmente e minimize privilégios. Para dependências Python, prefira versões fixas e verifique licenças. Use ferramentas como o `knip.json` (que já aparece no REA) para escanear licenças de terceiros. 

- **Desempenho:** Meça gargalos (profiling). Em operações intensivas (análise de binários, etc.), considere paralelizar (multi-thread ou multi-process) se possível, ou delegar a ferramentas otimizadas. Evite otimizações prematuras, mas esteja atento a *I/O bound* vs *CPU bound*. 

- **Logging e observabilidade:** Empregue o módulo `logging` em vez de `print`. Exporte logs estruturados (JSON ou formato consistente) para facilitar análise em produção. Diferencie níveis (INFO, DEBUG, ERROR). Como recomendado pelo *12-factor*, envie logs para stdout/stderr e deixe o sistema lidar com rotação/armazenamento. Em bibliotecas, use `logging.getLogger(__name__)` com `NullHandler` por padrão, para não forçar configuração no usuário. Considere uso de métricas (ex.: Prometheus, StatsD) se o projeto for serviço contínuo. 

- **Empacotamento:** Use `pyproject.toml` com `[build-system]` e `[project]` (PEP 621) para metadados (nome, versão seguindo semVer/PEP440, dependências, entry points de CLI). Documente a versão de Python suportada. Crie distribuíveis via `pip wheel` e, se for o caso, PKGBUILD para Arch ou uma página PyPI. Automatize releases (Git tags, CI para build/upload). Mantenha `CHANGELOG.md`.

- **Documentação:** Além de docstrings, escreva guias de usuário e contribuidores (README, CONTRIBUTING). Documente ambiente (requisitos OS/Wayland, variáveis). Use Markdown e links às fontes oficiais (REA, Ghidra, Hyprland). Adicione exemplos de uso. 

- **Observabilidade adicional:** Em ambientes Wayland/desktop, pense em relatórios visuais (ex.: notificações do sistema via `notify-send` quando uma análise termina) e trate erros amigavelmente. 

# Ecosistema e plugins relevantes

- **REA plugins/ferramentas:** REA já integra Hopper, Kuna, IDA, além de Ghidra. Também suporta **Frida** (para análise dinâmica, por ex. em JavaScript/Electron) e ferramentas web. A documentação lista um *Tool catalog* de módulos e comandos CLI suportados. Vale explorar se existem novos plugins ou provedores na comunidade (p.ex. integração com radare2/Rizin). 

- **Ghidra:** Além das ferramentas acima (Ghidrathon, Pyhidra), podem ser úteis plugins ou bibliotecas de terceiros (por exemplo, *Cutter* (UI do radare2), *binwalk* para firmwares, *capstone*/unicorn para emulação, *angr* para análise avançada). No contexto de REA, geralmente se mantêm nas ferramentas pré-existentes. 

- **Wayland/Hyprland:** Para captura de tela e clipboard, use **xdg-desktop-portal** com backend adequado: por exemplo, há o [xdg-desktop-portal-hyprland](https://github.com/hyprwm/xdg-desktop-portal-hyprland) para Hyprland. Em Omarchy/Hyprland, recomenda-se instalar *portal do Hyprland* (via `yay -S xdg-desktop-portal-hyprland-git` ou AUR) para permitir screenshots e atalho globais através do D-Bus. Alternativamente, pode-se usar o portal genérico (`xdg-desktop-portal-wlr` ou `-generic`) para suporte amplo.

- **Ferramentas Wayland:** Em vez de ferramentas X (como `import` do ImageMagick), use utilitários Wayland-friendly: por exemplo, `grim`/`slurp` para screenshots, ou interfaces via portal. Para terminal, Omarchy usa *foot* por padrão, mas fornece *Alacritty, Kitty* etc. Se o projeto abrir janelas gráficas (ex.: com Java Ghidra), XWayland entrará em ação automaticamente. Certifique-se de que o Wayland esteja configurado para permitir XWayland (quase todo compositor wlroots faz isso), caso Ghidra GUI precise. 

# UI/UX de ferramentas de engenharia reversa

- **CLI vs GUI:** Ferramentas como REA e Pyhidra são majoritariamente CLI (texto). Se for criar interface, considere abstrações simples (por exemplo, modular, linhas de comando com sub-comandos e flags), ou até uma interface textual interativa (curses) para guiar o fluxo. Documentação de comandos claros e ajuda (`--help`) é essencial. 

- **Experiência de usuário:** Em uma ferramenta de reversão, facilite a seleção de alvos (binários, processos) e mostre progresso (logging interativo). Ao usar Wayland, considere notificações visuais para conclusão (usando libnotify). Se houver GUI (pouco provável neste escopo), use temas sombrios correspondentes ao tema do sistema (Omarchy tem temas integrados) para consistência visual. 

- **Plugins de terceiros:** Caso se integre ao Ghidra ou REA via GUI, observe padrões: Ghidra tem temática clara e layout detalhado; imitar sua navegação de funções/pseudocódigo é difícil, mas o agente IA não precisa disso. Focar no **fluxo de trabalho do desenvolvedor** (auditórios de código, evidências do que foi analisado) é mais útil do que criar uma GUI pesada.

# Integração com Wayland/Hyprland (Omarchy)

- **Portal e Clipboard:** No Wayland, apps não podem capturar a tela ou ler outros janelas diretamente. O **xdg-desktop-portal** (subindo do D-Bus) resolve isso. No Hyprland/Omarchy, deve-se instalar o portal correto (ex.: `xdg-desktop-portal-hyprland`). Isso habilita funcionalidades como compartilhar tela e usar o clipboard de forma segura. Por exemplo, se o agente precisar tirar screenshot de uma janela para análise, deve chamar um portal DBus (ou ferramenta como `grim`) e aguardar permissão. 

- **XWayland:** Ghidra GUI (Java/Swing) roda sobre X11. No Wayland, o Hyprland inicia uma camada **XWayland** para esses apps. Certifique-se que XWayland esteja ativado no sistema (geralmente é). Isso significa que, do ponto de vista da aplicação, nada muda – mas limitadores do Wayland (clipboard, screenshots) usarão portais. Se o código Python abrir GUI (menos comum), considere usar bibliotecas Wayland-aware (ex: GTK3 pode rodar em Wayland). 

- **Atalhos globais:** Hyprland permite configurar atalhos do sistema (ex: tecla PrintScreen). Os portais (XDPH) podem expô-los. Por exemplo, para ligar captura, pode-se usar atalho do Hyprland apontando para `grim` ou para um script Python. Essa configuração ficará em `/etc/xdg/hypr/hyprland.conf` ou similar. 

- **Notificações e temas:** Use `notify-send` ou bibliotecas de notificação (como `pynotify`) para feedback visual. Omarchy segue temas (catppuccin, etc.); para UI simples use cores neutras ou siga variáveis de tema (ex.: `$GTK_THEME` ou configs do portal de ambiente) para consistência. Prefira texto claro.

- **Terminal:** Omarchy incorpora vários (foot, alacritty, kitty). Se precisar capturar saída, usar tabs ou multiplexadores (tmux) para manter logs. Note que no Wayland, atalhos de terminal são gerenciados pelo próprio terminal (ex.: foot usa padrão). Ajuste nas configurações do terminal a compatibilidade com o shell e env variáveis (ex: `TERM` correto). 

- **Dependências no Arch/Omarchy:** Ghidra já está nos repositórios do Arch (exemplo: [ghidra 12.2-1](https://archlinux.org/packages/extra/x86_64/ghidra/)– tamanho ~745 MB, data recente). Instale via `pacman -S ghidra`. Node.js e npm também estão no repositório oficial. Python3 geralmente 3.11+ e ferramentas (pip, venv) já integradas. O Omarchy custom adiciona habilidades AI, mas mantém compatibilidade com pacman/AUR. Para pacotes Python, prefira **pip dentro de venv** ou PKGBUILD específicos. 

# Distribuição e manutenção em Arch/Omarchy

- **Pacotes e versões:** Para uma aplicação Python no Arch, duas opções: manter como repositório git/PyPI e instruir a instalar via pip, ou criar um **PKGBUILD** e hospedá-lo no AUR. No AUR/Arch, atribua dependências de tempo de compilação (Node, npm, Ghidra [já no repositório], JDK etc.) e runtime (pyhidra, etc). Atente para rotinas de *makepkg*, testando builds limpos. Mantenha o `PKGBUILD` atualizado com a versão do PyPI e repita build em releases. 

- **Configuração:** Scripts de instalação devem detetar ambiente Arch: por exemplo, usar `pacman` em vez de apt. O REA usa `npx rea-agents setup`, mas em um projeto Python integrado, talvez se prefira instalar `rea-agents` via npm global. Documente no projeto que *Node.js ≥16*, *npm*, *JDK*, *Ghidra instalado* são pré-requisitos. Em Arch/Omarchy, isto normalmente se resolve com `pacman -S nodejs npm jdk-openjdk ghidra`. 

- **Atualizações:** Arch é rolling-release; o código deve ser testado frequentemente contra atualizações do sistema (especialmente bibliotecas do Python, versões do Ghidra). Use CI para testar contra imagens Arch recentes. Forneça instruções de atualização do próprio código (ex.: `git pull && pip install -r requirements.txt`). Em releases oficiais, inclua `change log` e datas para rastreabilidade.

- **Segurança:** Como Arch tende a receber updates de segurança rápidos, não trave versões de sistema nas instruções. Porém, para Python use intervalos seguros no `pyproject.toml` e preferencialmente `poetry.lock` ou `requirements.txt` fixo. Valide integridade de downloads (checksums, GPG) especialmente para o pacote Ghidra (não requer download via HTTP no script, pois usa `pacman` que já verifica assinaturas).

# Proposta de arquitetura de integração

Propõe-se uma **arquitetura modular e incremental** para integrar REA, Ghidra e a aplicação Python no ambiente Hyprland/Omarchy:

- **Módulo de auditoria:** Um componente inicial (script ou etapa do agente) que escaneia o repositório em busca de artefatos: estrutura de diretórios, arquivos importantes (`README`, `pyproject.toml`, testes, scripts REA, .yaml/.json de config), versões das dependências (env, Node, Ghidra). Isso identifica o escopo atual sem presunções. Exemplo de validação: executar `pytest --maxfail=1 --disable-warnings -q`, `flake8 .`, e comando `rea --version` (ou `npx rea-agents --version`) para checar instalação.

- **Módulo de integração REA:** Script que testa comandos REA da CLI no ambiente: por exemplo, usar `npx rea-agents analyze-native-target /caminho/para/bin --json` e assegurar que Ghidra/IDA estão acessíveis. Registrar as versões usadas (REA, Ghidra, JDK) no relatório. Estabelecer assim que REA está operacional.

- **Módulo de integração Ghidra/Python:** Usar *Pyhidra* para um teste de importação de binário: p.ex. `with pyhidra.open_program('binario.exe'):` e executar uma operação mínima (ler byte de código). Isso valida o ambiente Ghidra+Python. Registrar logs de sucesso.

- **Workflow de desenvolvimento incremental:** Com base no levantamento, definir **fases** de implementação:
  1. **Preparação:** Configurar ambientes virtuais (`venv`), instalar dependências (`pip install .`, `npm install` conforme `package.json`).
  2. **Qualidade de código:** Adicionar e configurar linting (p.ex. `.flake8`, `ruff`), formatação (`black` ou `isort`), tipo (`mypy`). Commit inicial para aplicar estilos.
  3. **Testes:** Escrever testes faltantes, por exemplo, funções que interagem com REA CLI devem ter testes simulando casos de uso principais. Integrar `pytest` e cobertura (`coverage.py`).
  4. **Funcionalidades REA/Ghidra:** Implementar as ações principais usando REA e/ou Pyhidra. Por exemplo, adicionar uma função `analyze_with_rea()` que invoca REA via `subprocess` e processa o JSON de retorno. Cada novo método deve ter testes (pode-se usar *mocks* para a chamada externa, ou binários de teste para análise).
  5. **UI/UX e integrações extras:** Se necessário, script para captura de tela (`grim`) ou integração com `xdg-desktop-portal` para Hyprland, testando em sessões Wayland. Ex.: um teste que chama portal via `gdbus` e garante retorno.
  6. **Documentação:** A cada fase, atualizar README, comentários no código, e manter um registro (CHANGELOG ou docs) das decisões arquiteturais (por que usamos REA CLI vs Pyhidra, por exemplo).

- **Preservação de compatibilidade:** Ao adicionar novas funcionalidades, crie interfaces que não quebrem a API existente (se houver). Use *feature flags* ou configurações opcionais para novos caminhos. Verifique regressões rodando testes antigos a cada iteração. 

- **Validação e critérios de aceite:** Critérios incluem: todos os testes passam; a CLI principal (`python main.py` ou similar) continua funcionando com casos existentes; comandos de análise (ex.: `rea analyze-javascript`) retornam resultados válidos; em Hyprland screenshots e notificações funcionam conforme esperado; logs demonstram a integração bem-sucedida. Assegurar que o agente não *invente* saídas: por exemplo, se o código deva gerar um arquivo de evidência, o teste verifica que o arquivo existe e contém dados plausíveis (e não uma string fixa).

- **Tratamento de incertezas:** O prompt deve instruir o agente IA a *não assumir requisitos não explicitados*. Tudo que não estiver documentado no repositório deve ser tratado como incerto: o agente deve checar por exemplos/testes do que já existe, e perguntar (ou parar) se faltar clareza. Decisões presumidas (ex.: “o agente deve usar Ghidra 12.2”, “usar Python 3.11”) precisam ser justificadas ou parametrizadas. Segurança: avisar ao agente para não executar downloads externos automáticos nem revelar informações sensíveis. 

- **Decisões e resultados:** Ao final, documente cada grande decisão (por ex.: “optamos por pyhidra em vez de REA CLI para esta análise porque …”, “adotamos formato JSON nos logs para facilitar parsers”). Indique fontes quando possível. O relatório final deve ser claro, em Português, com passo a passo e evidências (ex.: linhas de log, trechos de teste, capturas do REA/Ghidra).

# Prompt operacional (para copiar e colar)

```
Você é um agente de IA colaborativo focado em engenharia de software. Atua como analista/auditor de código Python. Contexto: há um projeto em Python que usa REA (Reverse Engineer Anything) e o toolkit Ghidra. O ambiente alvo é Linux (Omarchy Linux com Hyprland, Wayland). Seu objetivo é **aprimorar o código existente** sem quebrar funcionalidades atuais.

Regras não negociáveis:
- Foco apenas nos artefatos existentes: código, documentação, scripts de configuração. Não invente requisitos nem funcionalidades fora do escopo.
- Preserve compatibilidade: não altere comportamentos existentes sem justificativa clara e testes de regressão.
- Testes são essenciais: implemente testes automatizados (`pytest` ou similar) para cada mudança. Documente resultados reais de testes, não invente.
- Documente cada passo: explique decisões técnicas e referências (citar manual do projeto).
- Trate o terminal de forma confiável: por exemplo, use `gdbus`/`xdg-desktop-portal` para captura/clipboard no Wayland; use `subprocess` para comandos externos (`rea` CLI, `pyhidra`).

Fluxo em fases:
1. **Auditoria do repositório:** Liste arquivos e estruturas existentes (`tree`, `README`, `pyproject.toml`, `package.json`, scripts REA). Execute comandos básicos (tests, linters, `rea --version`, `ghidra` headless) para mapear o ambiente. Documente versões de Node, Python, Ghidra.
2. **Descobrir objetivos atuais:** Pela análise do código e documentação, identifique o propósito do projeto (que análise faz, entradas/saídas). Enumere pontos de interesse (ex.: uso de REA CLI, funções de decompilação) sem assumir nada extra.
3. **Planejamento:** Liste tarefas priorizadas para melhorias verificáveis. Exemplos: configurar linting (flake8), implementar testes de unidade existentes, integrar `pyhidra` ou chamadas REA CLI, adicionar logging estruturado. Cada tarefa deve ter critérios de aceite claros (ex.: “rodar pytest sem erros”, “comando `python main.py --analyze bin` retorna JSON válido”).
4. **Implementação incremental:** Para cada tarefa:
   - Explique a abordagem com breves notas.
   - Codifique a melhoria no repositório.
   - Escreva/atualize testes para verificar o comportamento e compatibilidade.
   - Execute e mostre saídas dos testes relevantes.
   - Confirme que nada anterior quebrou (mesma interface principal, etc).
5. **Validação de integrações:** Teste a integração REA/Ghidra/Wayland:
   - Exemplo: use um binário de teste (pode criar um pequeno executável) e execute `npx rea-agents analyze-native-target <binário> --json`. Verifique saída JSON.
   - Se usar Pyhidra: abra um binário simples (`with pyhidra.open_program("exemplo.bin"):`) e extraia algo (ex.: `getListing()`), exibindo um exemplo de resultado.
   - Para Wayland: capture uma área da tela usando `grim` ou portal `gdbus`. Documente os comandos e outputs.
6. **Documentação final:** Atualize README (ou crie um novo documento) explicando como instalar e usar o projeto (inclua requisitos: Node, Ghidra, portals). Liste as decisões arquiteturais e links úteis (REA docs, Ghidra docs).
7. **Relatório:** Compile o relatório final em Português, estruturado: objetivos, etapas executadas, resultados, decisões. Inclua evidências (logs, trechos de código) e mencione fontes externas quando relevantes (nomes de ferramentas, guias oficiais). 

Critérios de aceite gerais:
- Código Python segue PEP8 e possui tipagem mínima (tipo básico nos parâmetros principais).
- Há testes (`pytest`) cobrindo funcionalidades-chave.
- Logs informativos em stdout (sem prints furtivos). 
- Integração REA: comandos `rea`/`npx` executam sem erro e produzem saída JSON esperada (como verificado manualmente).
- Integração Ghidra: Pyhidra/Headless geram análise sem travar (verificar um exemplo rápido).
- No Hyprland: screenshots ou atalhos usados funcionam, ou é documentado como configurar (ex.: instruções para instalar `xdg-desktop-portal-hyprland`).
- A nova versão do código não introduz alertas ou erros de linter/teste.

Segurança: Não execute código não aprovado; não exponha credenciais; evite dependências não padronizadas sem revisão.

Formato do relatório final: Use Markdown, com seções claras. Inclua lista de fontes citando links diretos (README REA, docs Ghidra, guias Python, etc.) e data de acesso/publicação quando possível. 
```