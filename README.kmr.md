# Clause

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11.5+](https://img.shields.io/badge/python-3.11.5+-blue.svg)](https://www.python.org/downloads/)
[![GitHub stars](https://img.shields.io/github/stars/HappyHackingSpace/clause.svg)](
  https://github.com/HappyHackingSpace/clause/stargazers
)
[![GitHub forks](https://img.shields.io/github/forks/HappyHackingSpace/clause.svg)](
  https://github.com/HappyHackingSpace/clause/network
)

[English](README.md) · Kurmancî

Polîtîkaya nepeniyê ya malperekê ji serî heta dawiyê analîz bike: URLa polîtîkayê **bi awayekî otomatîk bibîne**, nivîsa paqij
**bîne** (pêşî HTTP, paşê Selenium wekî alternatîf), naverokê **parçe bike**, wê bi rûbrîkeke rêkxistî bi LLMekê **binirxîne**,
û puanên kategoriyan **bike yek** puaneke giştî bi xalên xurt, rîsk, nîşanên xeterê (red flag) û pêşniyaran.

> **Beşek ji [Happy Hacking Space](https://github.com/HappyHackingSpace): rêxistineke ku ji aliyê
> civakê ve tê birêvebirin û li ser ewlehî, AI û pêşdebirina nermalavê disekine.**

## Mîmarî û Çawa Dixebite

```mermaid
flowchart TD
    A["Site or document URL"] --> B{"--source"}
    B -- "ota, or auto with a copy" --> C["Open Terms Archive copy"]
    B -- "site, or auto without a copy" --> D{"Already a policy URL,<br/>or --no-discover?"}
    D -- "yes" --> F
    D -- "no" --> E["Discovery: ranked links on the page and homepage,<br/>then sitemaps, then common paths<br/>(top candidates checked in parallel)"]
    E --> F["Fetch the text over HTTP<br/>(Selenium for pages that need scripts)"]
    C --> G["Split into chunks"]
    F --> G
    G --> H{"Same text as a cached run?"}
    H -- "yes" --> J
    H -- "no" --> I["Score the chunks in parallel with the LLM<br/>(Gemini or any OpenAI-compatible API)"]
    I --> J["Check each reply: quotes must appear verbatim,<br/>notes that echo the rubric are dropped"]
    J --> K["Aggregate: weighted score, A to E grade,<br/>named clauses, GDPR, CCPA and LGPD checklists"]
    K --> L["Privacy policies: third parties the policy does not name,<br/>Global Privacy Control"]
    L --> M["Changes since the last version seen"]
    M --> N["Report: JSON, terminal summary, or HTML"]
```

## Taybetmendî

- **Motora Gelek Providerên LLMê**: Li gorî pêşgira navê modelê bê navber di navbera **Google Gemini** (bi SDKya fermî `google-genai`) û modelên **OpenAI GPT** de biguherîne.
- **Dîtina otomatîk**: Rêyên berbelav → robots.txt/sitemap → lînkên footerê.
- **Derxistina bi pêşengiya HTTPyê**: `trafilatura` (nivîsa paqij) an `BeautifulSoup` wekî alternatîf; **Selenium** ji bo rûpelên dînamîk.
- **Puandana rêkxistî (JSON)**: Ji bo her kategoriyê puan (0–10) û sedem; di `scoring.py` de dibin puaneke giştî ya 0–100.
- **Parçekirina mîhengbar**: Parvekirina rekursîv a ku paragrafan nas dike; `--max-chunks` sînorê hişk ji bo kontrolkirina lêçûn/derengmayînê.
- **CLIya sade**: Raporên `summary`, `detailed` an `full` hilbijêre.

## Avahiya Projeyê

```
clause/
├── src/clause/                    # Importable library and the `clause` command
│   ├── __init__.py                # Public API (analyze, ask, AnalysisResult, ...)
│   ├── __main__.py                # `python -m clause`
│   ├── cli.py                     # `clause` and its subcommands
│   ├── analysis.py                # analyze(): load, chunk, score with the LLM, aggregate
│   ├── discovery.py               # Finding the policy or terms URL (links, sitemaps, paths)
│   ├── fetching.py                # HTTP and Selenium text extraction
│   ├── netguard.py                # Refusing non-public addresses (SSRF protection)
│   ├── ota.py                     # Open Terms Archive as a document source
│   ├── prompts.py                 # LLM prompts and rubrics
│   ├── scoring.py                 # Category weights and aggregation
│   ├── grading.py                 # A to E grade
│   ├── evidence.py                # Checking quotes against the document
│   ├── clauses.py                 # Named clauses (selling data, arbitration, ...)
│   ├── disclosures.py             # GDPR, CCPA, LGPD and DPDP checklists
│   ├── flows.py                   # `--flows`: data collected, why, and who gets it
│   ├── thirdparty.py              # Trackers the policy does not name
│   ├── gpc.py                     # Global Privacy Control
│   ├── changes.py                 # Differences between two versions
│   ├── cache.py                   # On-disk cache (URLs, chunk scores, last versions)
│   ├── reading.py                 # Reading time
│   ├── translation.py             # `--lang`: findings in another language
│   ├── find.py                    # `clause find`
│   ├── questions.py               # `clause ask`
│   ├── compare.py                 # `clause compare`
│   ├── watch.py                   # `clause watch`
│   ├── history.py                 # `clause history` (Wayback Machine)
│   ├── server.py                  # `clause serve` (HTTP API)
│   ├── mcp_server.py              # `clause mcp` (MCP server)
│   ├── bench.py                   # `clause bench` (agreement with ToS;DR)
│   ├── unfair_eval.py             # `clause eval` (LexGLUE UNFAIR-ToS scores)
│   ├── flows_eval.py              # `clause eval-flows` (OPP-115 scores for --flows)
│   ├── ask_eval.py                # `clause eval-ask` (PrivacyQA scores for `clause ask`)
│   ├── tosdr.py                   # ToS;DR grade lookup
│   ├── tosdr_audit.py             # `clause tosdr-audit`
│   ├── htmlreport.py              # Self-contained HTML reports
│   ├── badge.py                   # SVG grade badges
│   ├── parallel.py                # Running per-site work a few at a time
│   └── models.py                  # Result and error types
├── extension/                     # Browser extension (Chrome and Firefox)
├── benchmarks/                    # Site lists for `clause bench`
├── scripts/                       # Extension data export and icon drawing
├── tests/                         # pytest suite (no network or LLM needed)
├── docs/                          # MkDocs site: user guide, API reference, changelog
├── .github/workflows/             # CI, docs, release, Dependabot
├── pyproject.toml                 # Project configuration
├── requirements.txt               # Legacy requirements
├── .env.example                   # Environment template
├── RESULTS.md                     # Benchmarks & real-world scores (GitHub, TikTok, Meta)
├── LICENSE
└── README.md
```

## Pêdivî

- Python **3.11.5 an bilindtir**
- **Kilîta APIya OpenAI** (ji bo modelên GPT) û/an **kilîta APIya Google Gemini** (ji bo modelên Gemini)
- (Bijarte) **Chrome/Chromium** li ser makîneyê (alternatîfa Seleniumê; driver bi xwe saz dibe)

## Sazkirin

### Bi uv (Tê pêşniyarkirin)

```bash
# Clone the repository
git clone https://github.com/HappyHackingSpace/clause.git
cd clause

# Install dependencies
uv sync

# Activate the virtual environment
source .venv/bin/activate  # On macOS/Linux
# or
.venv\Scripts\activate     # On Windows
```

### Bi pip

```bash
# Clone the repository
git clone https://github.com/HappyHackingSpace/clause.git
cd clause

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On macOS/Linux
# or
venv\Scripts\activate     # On Windows

# Install dependencies
pip install -e .
```

## Mîheng

`.env.example` → `.env` kopî bike û agahiyên xwe yên têketinê tê de bicîh bike:

```
OPENAI_API_KEY=sk-************************
OPENAI_MODEL=gpt-4o

# Required if using Gemini models (e.g. gemini-2.5-flash)
GEMINI_API_KEY=AIzaSy*********************
```

## Bikaranîn

### Destpêka bilez (dîtina otomatîk, rapora kurte)

```bash
# Using uv
uv run python src/main.py --url https://www.example.com/ --report summary

# Using pip
python src/main.py --url https://www.example.com/ --report summary
```

### JSONa berfireh (puanên kategoriyan, sedem, nîşanên xeterê)

```bash
uv run python src/main.py --url https://www.example.com/ --report detailed
```

### Rêbazeke anînê ya diyarkirî bi zorê bi kar bîne

- Tenê HTTP (dema berdest be bileztir/paqijtir):

```bash
uv run python src/main.py --url https://www.example.com/ --fetch http --report detailed
```

- Tenê Selenium (ji bo rûpelên pir dînamîk):

```bash
uv run python src/main.py --url https://www.example.com/ --fetch selenium --report detailed
```

### Dîtina otomatîk derbas bike (URLeke polîtîkayê ya naskirî wekî xwe analîz bike)

```bash
uv run python src/main.py --url https://www.example.com/legal/privacy --no-discover --report detailed
```

### Eyarkirina parçekirin û lêçûn/derengmayînê

```bash
# Larger chunks = fewer requests (cheaper/faster), but slightly coarser analysis
uv run python src/main.py --url https://example.com --chunk-size 3500 --chunk-overlap 350 --max-chunks 30 --report summary
```

## Vebijarkên CLIyê (kurte)

- `--url` **(pêwîst)**: Rûpela sereke ya malperê an URLa rasterast a polîtîkaya nepeniyê.
- `--model` *(destpêk: env `OPENAI_MODEL` an `gpt-4o`)*: Navê modela chatê ya OpenAI.
- `--fetch` *(destpêk: `auto`)*: `auto` | `http` | `selenium`.
- `--no-discover`: URLa dayî bê dîtinê analîz bike.
- `--chunk-size` *(destpêk: 3500)* û `--chunk-overlap` *(destpêk: 350)*.
- `--max-chunks` *(destpêk: 30)*: Sînorê hişk; parçeyên dawîn tên yekkirin da ku hejmara daxwazan sînordar bimîne.
- `--report` *(destpêk: `summary`)*: `summary` | `detailed` | `full`.

## Derketin

- **summary**: puana giştî, pêbawerî, xalên xurt/rîskên sereke, hejmara nîşanên xeterê.
- **detailed**: puanên her kategoriyê (0–10), sedem, nîşanên xeterê yên bê dubare,
  pêşniyar lê zêde dike.
- **full**: hemû tomarên JSON ên her parçeyê bi rapora giştî re dihewîne.

## Nîşe û Şîret

- **Determînîzm**: Ji bo xebitandinên yekreng, `--fetch http` an `--fetch selenium` sabît bike û/an
  `--no-discover` bi URLeke polîtîkayê ya sabît bi kar bîne.
- **Malperên navneteweyî**: Klayenta HTTPyê `Accept-Language: en-US,en;q=0.9` datîne da ku
  cudahiyên locale kêm bike.
- **Selenium**: Piştrast bike ku Chrome/Chromium heye; `chromedriver-autoinstaller` dê driverekî
  guncav bi xwe bîne.

## Çareserkirina pirsgirêkan

- **`ImportError: lxml.html.clean ...`**
  Piştrast bike ku `lxml[html_clean]` sazkirî ye (ew di `requirements.txt` de heye).
- **Puanên pir nizm an ne yekreng**
  `--fetch selenium` biceribîne an URLa polîtîkayê ya eşkere bi `--no-discover` analîz bike. Hin malper
  li gorî herêm/sessionê naveroka cuda pêşkêş dikin.

## Ewlehî û Exlaq

Ev amûr **heurîstîkên analîza otomatîk** û nirxandinên ku LLM çêdike pêşkêş dike. Encaman
wekî piştgiriya biryarê bibîne, ne wekî şîreta hiqûqî. Her tim polîtîkaya resen review bike û ji bo
rewşên bikaranînê yên ku ji bo lihevhatinê krîtîk in bi şêwirmendekî pispor re bişêwire.

## Belge

- 📖 **[Belgeyên Tevahî](https://happyhackingspace.github.io/clause/)** - Rêbera bikarhêner
  û referansa APIyê ya temam
- 🚀 **[Rêbera Destpêka Bilez](https://happyhackingspace.github.io/clause/user-guide/)** - Bi
  lez dest pê bike
- 🔧 **[Referansa APIyê](https://happyhackingspace.github.io/clause/api/)** - Belgeyên APIyê
  yên berfireh
- 🤝 **[Beşdarî](https://happyhackingspace.github.io/clause/contributing/)** - Çawa
  beşdarî projeyê bibî

## Derbarê Happy Hacking Space

Ev proje beşek ji [Happy Hacking Space](https://github.com/HappyHackingSpace) e,
rêxistineke ku ji aliyê civakê ve tê birêvebirin û li ser van tiştan disekine:

- 🔒 **Lêkolîna Ewlehiyê** - Amûr û teknîk ji bo pisporên ewlehiyê
- 🤖 **AI û Fêrbûna Makîneyê** - Sepan û lêkolînên AIyê yên pratîk
- 💻 **Pêşdebirina Nermalavê** - Amûr û pirtûkxaneyên çavkaniya vekirî
- 🌐 **Avakirina Civakê** - Pêşdebir, lêkolîner û pisporên ewlehiyê dicivîne cem hev

### Projeyên Din

- [vulnerable-target](https://github.com/HappyHackingSpace/vulnerable-target) - Hawîrdorên bi
  qestî qels ji bo perwerdeya ewlehiyê
- [events](https://github.com/HappyHackingSpace/events) - Rêbera çalakiyên civakê
- [site](https://github.com/HappyHackingSpace/site) - Malpera Happy Hacking Space

## Beşdarî

Em beşdariyan bi kêfxweşî pêşwazî dikin! Ji bo hûrguliyan li
[Rêbera Beşdariyê](https://happyhackingspace.github.io/clause/contributing/) binêre.

1. Depoyê fork bike
2. Branchekê taybetmendiyê çêke (`git checkout -b feature/amazing-feature`)
3. Guhertinên xwe commit bike (`git commit -m 'Add some amazing feature'`)
4. Branchê push bike (`git push origin feature/amazing-feature`)
5. Pull Requestekê veke

## Piştgirî

- 🐛 **Raporên Bugan**: [GitHub Issues](https://github.com/HappyHackingSpace/clause/issues)
- 💬 **Nîqaş**: [GitHub Discussions](https://github.com/HappyHackingSpace/clause/discussions)
- 📧 **Têkilî**: [Happy Hacking Space](https://github.com/HappyHackingSpace)

## Dîroka Stêrkan

[![Grafîka Dîroka Stêrkan](https://api.star-history.com/svg?repos=HappyHackingSpace/clause&type=Date)](https://star-history.com/#HappyHackingSpace/clause&Date)

## Lîsans

Ev proje di bin Lîsansa MIT de ye: ji bo hûrguliyan li pelê [LICENSE](LICENSE) binêre.

## Spas

- Ji aliyê civaka [Happy Hacking Space](https://github.com/HappyHackingSpace) ve bi ❤️ hatiye avakirin
- Bi hêza modelên GPT ên OpenAIyê dixebite
- Ji bo derxistina naveroka webê [trafilatura](https://github.com/adbar/trafilatura) bi kar tîne
- Ji hewcedariya zelaliyeke baştir a polîtîkayên nepeniyê îlham girtiye
