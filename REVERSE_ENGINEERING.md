# 🔬 Engenharia reversa — REA + Ghidra no JARVIS

Este documento descreve a integração entre o **REA (Reverse Engineer Anything)**
e o **Ghidra** dentro do MARK LX: o que ela faz, como instalar, como usar e
por que cada decisão foi tomada.

O assistente passa a poder ler um programa compilado **sem executá-lo**: dizer do
que se trata, como ele é organizado, quais funções tem, e o que uma função
faz.

> ⚖️ **Analise apenas o que é seu.** REA e Ghidra são ferramentas de
> engenharia reversa legais para software que você possui, para investigação
> de segurança autorizada e para interoperabilidade. Analisar software
> comercial alheio pode violar a lei do direito autoral do seu país. O
> ferramenta não executa o alvo, mas isso não muda a responsabilidade legal
> de quem o aponta para ele.

---

## 🎯 O que faz

| Ação | Quem responde | O que devolve |
|---|---|---|
| `status` | o próprio JARVIS | o que está instalado: REA, Ghidra, JDK |
| `doctor` | REA | a saúde dos provedores, um por um |
| `analyze` | REA + Ghidra | visão geral: formato, arquitetura, segmentos, contagem de funções e strings |
| `inspect` | REA | observações, ramos não explorados e as próximas sondas |
| `functions` | Ghidra (PyGhidra) | a lista de funções encontradas |
| `decompile` | Ghidra (PyGhidra) | o pseudocódigo C de uma função |

**O REA é o analista; o Ghidra é o microscópio.** O REA responde "o que é isto
e o que ele faz" e devolve a evidência junto; o Ghidra, aberto diretamente,
responde as perguntas estreitas que o JSON do REA não detalha — a lista exata
de funções e o pseudocódigo de uma delas.

---

## 📋 Requisitos

| Requisito | Versão | Porquê |
|---|---|---|
| **Node.js** | ≥ 18 | o REA é escrito em Node/TypeScript |
| **npm** | — | instala o `rea-agents` |
| **REA** | 7.x | `npm install -g rea-agents` |
| **Ghidra** | **12.2 ou maior** | o provedor Ghidra do REA recusa versões anteriores (`unsupported_version`) |
| **JDK** | **25 ou maior** | o provedor Ghidra do REA exige um JDK 64-bit completo, 25+ |
| **PyGhidra** | 3.2+ | só para `functions` e `decompile` |
| **Python** | 3.11–3.13 | o do próprio JARVIS |

No Arch/Omarchy:

```bash
pacman -S nodejs npm ghidra jdk-openjdk
npm install -g rea-agents
```

### ⚠️ O detalhe que mais derruba a integração

O REA **não avisa qual diretório do Ghidra ele olhou**, e recusa um Ghidra
antigo no meio do JSON, sem dizer qual recusou. Numa máquina com dois Ghidras
instalados — `/opt/ghidra` e `~/.local/opt/ghidra_12.2_PUBLIC` — ele pega o
errado e o único sintoma é um erro.

Por isso o JARVIS **descobre** o ambiente antes de trabalhar, e diz o que
escolheu:

```
nota  skipped /opt/ghidra (Ghidra 12.1.2; REA needs 12.2+)
nota  using Ghidra 12.2 at /home/…/.local/opt/ghidra_12.2_PUBLIC
nota  skipped JDK 21.0.13 at /usr/lib/jvm/java-21-openjdk (REA needs 25+)
nota  using JDK 25.0.5.1 at /home/…/mise/installs/java/lts
```

Você não precisa exportar `GHIDRA_INSTALL_DIR` nem `JAVA_HOME`: o JARVIS
descobre, confere a versão e passa o ambiente correto ao REA. Se quiser
forçar um caminho, as variáveis de ambiente continuam respeitadas — elas
têm prioridade sobre a descoberta.

---

## ⚙️ Instalação

### 1. O REA

```bash
npm install -g rea-agents
rea --version          # 7.0.0
rea doctor --json      # a saúde de tudo
```

### 2. O PyGhidra (opcional — só para `functions` e `decompile`)

O Ghidra traz o PyGhidra junto, então dá para instalar **sem rede**, direto da
cópia que já está no disco:

```bash
GHDIR=~/.local/opt/ghidra_12.2_PUBLIC      # ou /opt/ghidra
pip install --no-index --find-links \
  "$GHDIR/Ghidra/Features/PyGhidra/pypkg/dist" pyghidra
```

Ou pela PyPI, se preferir: `pip install pyghidra`.

> O nome do módulo mudou entre as versões: nas versões antigas era `pyhidra`,
> no Ghidra 12.2 é **`pyghidra`**. O JARVIS usa o nome novo e o erro de
> importação diz qual instalar.

### 3. Conferir

```bash
rea doctor --json | head -20
```

Provedor `ghidra` com `available: true` é o sinal de que está tudo certo.

---

## 💬 Usando pelo JARVIS

A ferramenta aparece para o modelo como `reverse_engineering`. Fale com ela
como falaria com o assistente:

> *"analisa este binário"* · *"quais funções ele tem?"* · *"decompila a função main"*

Pela linha de comando:

```bash
python - <<'PY'
from core import reverse as R
print(R.status())
print(R.analyze("/caminho/para/binario")["data"]["normalized_result"])
PY
```

Pela CLI do REA, direto:

```bash
rea analyze ./alvo --json                 # visão geral
rea inspect-artifact ./alvo --json        # observações e próximas sondas
rea capabilities --json                   # provedores disponíveis
```

O REA responde **sempre em JSON**, e o envelope de erro é o mesmo formato:

```json
{ "code": "COMMAND_NOT_FOUND", "message": "'x' is not a command for 'rea'." }
```

> O nome dos comandos mudou entre versões do REA. `analyze-native-target`,
> citado em material antigo, **não existe** no REA 7 — o equivalente é
> `analyze` (e `inspect-artifact` para a inspeção mais próxima).

---

## 🖥️ Wayland / Hyprland

A captura de tela no Wayland passa pelo portal do D-Bus. Neste ambiente:

| Caminho | Funciona | Como |
|---|---|---|
| `grim` | ✅ | `grim captura.png` — captura a tela inteira, **sem permissão** |
| `grim` + `slurp` | ✅ | `grim -g "$(slurp)" arquivo.png` — captura uma área |
| Portal `org.freedesktop.portal.Screenshot` | ✅ | `gdbus call --session --dest org.freedesktop.portal.Desktop --object-path /org/freedesktop/portal/desktop --method org.freedesktop.portal.Screenshot.Screenshot "" '{"interactive": <false>}'` |
| Portal, com o valor da variante | — | o `gdbus` exige a variante tipada: `<false>`, e não `false` |

O portal do Hyprland (`xdg-desktop-portal-hyprland`) é um **serviço D-Bus**, não
um programa — por isso `command -v` não o encontra. Verifique com o pacote:

```bash
pacman -Q xdg-desktop-portal-hyprland
```

A captura do portal é assíncrona: a chamada devolve o caminho da requisição, e
o resultado vem no sinal `Response`:

```bash
REQ=$(gdbus call --session --dest org.freedesktop.portal.Desktop \
      --object-path /org/freedesktop/portal/desktop \
      --method org.freedesktop.portal.Screenshot.Screenshot "" \
      '{"interactive": <false>}' | grep -oE "/org/freedesktop/portal/desktop/request/[^']*")
sleep 3
gdbus call --session --dest org.freedesktop.portal.Desktop \
      --object-path "$REQ" --method org.freedesktop.portal.Request.Response
```

---

## 🧭 Decisões

**Por que REA e Ghidra juntos, e não só o REA?**
O REA é a interface de alto nível: traz evidência, limitações e honestidade
sobre o que não conseguiu estabelecer — o que é exatamente o que um assistente
deve dizer. Mas a resposta vem estruturada, e a pergunta "quais funções tem
exatamente?" e "o que esta função faz?" pedem o Ghidra diretamente. São
dois custos diferentes para dois tipos de pergunta.

**Por que descobrir o ambiente em vez de confiar no shell?**
Porque o shell que iniciou o JARVIS raramente tem `GHIDRA_INSTALL_DIR` e
`JAVA_HOME` certos, e o REA não diz onde olhou. Descobrir é a diferença entre
"a integração funciona" e "a integração funciona se você lembrar de exportar
duas variáveis antes de abrir o app".

**Por que o Ghidra e o REA rodam em thread separada?**
Uma análise de um binário grande leva minutos. O contrato do JARVIS é claro:
uma ferramenta devolve uma frase curta e o trabalho pesado acontece fora do
caminho da conversa, com o resultado aparecendo na tela.

**Por que o banco do Ghidra é temporário?**
É o padrão do REA e o comportamento correto por omissão: as anotações
descartadas junto com a sessão significam que o JARVIS não deixa lixo no
computador do usuário, e o binário original nunca é tocado.

**Por que os testes são um script e não pytest?**
O projeto inteiro usa scripts simples com um `check()` e um contador — é o
padrão de `core/_*_tests.py`. Um `pytest` aqui seria um framework dentro de
um projeto que não usa framework de testes, e o `detect_stack()` do próprio
JARVIS não o encontraria. A suíte nova segue a convenção.

**Por que os testes não dependem do REA nem do Ghidra?**
Porque a suíte tem que rodar em segundos e em qualquer máquina. Os testes
montam uma instalação falsa do Ghidra e do JDK em disco e um `rea` falso que
responde JSON — assim o caminho real de subprocesso e o parsing real são
exercitados, sem abrir o Ghidra. O que depende do Ghidra de verdade é
verificado à parte, com evidência registrada.

---

## 🚧 Limites conhecidos

- **O REA só fala de alvos que ele reconhece.** Um formato exótico devolve um
  envelope de erro, não uma análise.
- **Binários sem símbolos** dão nomes `FUN_00101020`. A lista ainda é útil; os
  nomes não são.
- **O pseudocódigo é uma leitura, não o original.** O Ghidra reconstrói C a
  partir de máquina; nomes de variáveis e estruturas saem differentes do
  código-fonte.
- **A análise consome tempo e memória.** O teto padrão é 900 s por operação.
- **O REA responde em JSON, mas o formato é versionado.** O JARVIS lê
  `normalized_result` e `subject.identity`; se o REA mudar esses nomes, o
  sumário fica vazio — o JSON bruto continua disponível em `data`.

---

## 🔗 Fontes

- REA — repositório e CLI: <https://github.com/morluto/rea> · <https://rea.tools>
- Ghidra (NSA): <https://ghidra-sre.org> · documentação da API:
  <https://ghidra.re/ghidra_docs/api/>
- PyGhidra: <https://github.com/NationalSecurityAgency/ghidra/tree/master/Ghidra/Features/PyGhidra>
- Portal do Hyprland: <https://github.com/hyprwm/xdg-desktop-portal-hyprland>
- Arch Linux — `ghidra`: <https://archlinux.org/packages/extra/x86_64/ghidra/>

---

*Auditado em 2026-12-01 neste ambiente: REA 7.0.0 · Ghidra 12.2 · JDK 25.0.5.1 ·
Node 26.13.1 · Python 3.13.18 · Hyprland/Wayland com `grim` e o portal do
Hyprland instalados.*
