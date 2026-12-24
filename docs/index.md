# Clause

**Clause** reads a website's privacy policy and terms of service and grades them, quoting the text behind
every finding.

## 🚀 Features

- **AI-Powered Analysis**: Uses advanced language models to extract key information from privacy policies
  and terms of service
- **Comprehensive Scoring**: Ten weighted categories per document type, plus an A-E grade using ToS;DR's rules
- **Verified Evidence**: Supporting quotes are checked against the policy text; invented quotes are dropped
- **Easy Integration**: Simple Python API for seamless integration into your workflow
- **Web Scraping**: Automatically extracts privacy policy content from websites
- **Caching**: Results are cached by a hash of the policy text, so unchanged policies are free to re-check
- **Change Tracking**: Reports which sentences changed since the last run, with the previous grade
- **Named Clauses**: Specific practices such as selling data, training AI on your content, or forced
  arbitration, each reported only with a verified quote and the GDPR, CCPA, or unfair-terms provision it
  touches. The terms clauses cover all eight CLAUDETTE unfair-clause categories
- **GDPR, CCPA, LGPD and DPDP Checklists**: Checks a privacy policy for the information GDPR Articles 13 and 14, the
  CCPA/CPRA, and (opt-in with `--law`) Brazil's LGPD and India's DPDP Act require
- **Third Parties and GPC**: Lists trackers the homepage loads that the policy never names, and whether the
  site declares that it honors Global Privacy Control
- **Open Terms Archive**: Reads the cleaned, versioned copy Open Terms Archive keeps instead of scraping
- **Questions**: `clause ask` answers a question from the document with quotes that are checked against it
- **Compare and Watch**: `clause compare` lines up several sites; `clause watch` reports changed documents
  as an Atom feed or webhook, and `clause history` shows past changes from the Wayback Machine
- **App Store Labels**: `clause app` reads an app's App Store or Google Play privacy label, and `--check`
  flags what the linked policy says (with a verified quote) that the label leaves out
- **ToS;DR Cross-check**: Shows the community ToS;DR grade next to the analyzer's own
- **HTTP API, MCP Server, and Browser Extension**: `clause serve` with SSRF protection, `clause mcp` for AI
  assistants, and a Manifest V3 extension that can also run on your own model endpoint without a server

## 🎯 What It Does

Clause helps you:

- **Extract Key Information**: Automatically identify data collection practices, sharing policies,
  and user rights
- **Score Privacy Policies**: Get quantitative scores on various privacy aspects
- **Compare Policies**: Analyze several sites' policies or terms side by side
- **Generate Reports**: Create detailed analysis reports for stakeholders

## 🏃‍♂️ Quick Start

### Installation

To use the `clause` command anywhere:

```bash
uv tool install git+https://github.com/HappyHackingSpace/clause
clause github.com
```

From a clone:

```bash
# Clone the repository
git clone https://github.com/HappyHackingSpace/clause.git
cd clause

# Using uv (recommended)
uv sync

# Or using pip
pip install -e .
```

### Basic Usage

```bash
# Analyze a homepage URL: auto-discovery will attempt to resolve a policy page
uv run clause https://example.com

# Terms of service, or both documents
uv run clause https://example.com --doc-type terms
uv run clause https://example.com --doc-type both --json

# Analyze a known policy URL directly
uv run clause https://example.com/privacy-policy --no-discover

# Ask one question, or compare sites
uv run clause ask signal.org "Do they sell my data?"
uv run clause compare signal.org whatsapp.com --html compare.html
```

`clause --help` lists every subcommand; `clause <command> --help` shows its options.

```python
from clause import analyze

result = analyze("https://example.com", doc_type="terms")
print(result.grade, result.overall_score)
```

## 📊 Analysis Dimensions

The analyzer evaluates privacy policies across ten key dimensions (terms of service have their own ten;
see the [API reference](api.md#terms-of-service-categories--weights)).  
Each dimension is scored on a **0–10 scale**, then combined with weights to produce a final **0–100 overall score**.

- **Lawful Basis & Purpose**: Whether the policy explains clear purposes for processing and, where relevant, the legal basis or justification.  
- **Collection & Minimization**: How clearly the policy describes the types of data collected and whether collection is limited to what is necessary.  
- **Secondary Use & Limits**: Whether the policy restricts or explains additional uses beyond the original purpose.  
- **Retention & Deletion**: Clarity on how long data is kept, deletion practices, or criteria for determining retention.  
- **Third Parties & Processors**: Disclosure of processors, vendors, or third parties with whom data is shared, and their roles.  
- **Cross-Border Transfers**: Information on transfers outside the user’s country/region and safeguards in place.  
- **User Rights & Redress**: How users can exercise rights such as access, correction, deletion, or complaint, and available escalation channels.  
- **Security & Breach**: Security measures described and any statements about breach notification or handling.  
- **Transparency & Notice**: Overall clarity, structure, contact details, and how users are informed of updates or changes.  
- **Sensitive Data, Children, Ads & Profiling**: How sensitive categories are handled, rules for children’s data, use of data for advertising, and automated decision-making/profiling.

## 🔧 Advanced Features

- **Flexible Fetching**: Choose between `auto`, `http`, or `selenium` modes.  
- **Configurable Chunking**: Control `--chunk-size`, `--chunk-overlap`, and `--max-chunks` for long policies.  
- **Multiple Report Levels**: Select `summary`, `detailed`, or `full` output.  
- **Model Override**: Use `--model` or the `OPENAI_MODEL` environment variable to select your OpenAI model.  
- **Second Opinion**: Add `--tosdr` to compare with the site's ToS;DR grade.  
- **HTTP API**: `uv sync --extra server && uv run clause serve`; see the [API reference](api.md#http-api).  

## 📚 Documentation

- [User Guide](user-guide.md) - Complete guide to using the analyzer
- [API Reference](api.md) - Detailed API documentation
- [Contributing](contributing.md) - How to contribute to the project

## 🤝 Contributing

We welcome contributions! Please see our [Contributing Guide](contributing.md) for details on how to get started.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](../LICENSE) file for details.

## 🆘 Support

- **Issues**: Report bugs or request features on [GitHub Issues](https://github.com/HappyHackingSpace/clause/issues)
- **Discussions**: Join our community discussions on [GitHub Discussions](https://github.com/HappyHackingSpace/clause/discussions)
- **Discord**: Join our [Happy Hacking Space Discord](https://discord.gg/happyhackingspace)

---

*Built with ❤️ for privacy-conscious developers and organizations*
