"""Write the languages ``--lang`` accepts, from the Unicode CLDR data that Babel ships.

``--lang`` only ever puts a name from this table into a prompt, never the caller's own
text. Babel is a docs dependency (11 MB), too heavy to install with Clause for one
option, so the table is generated once and committed. tests/test_language.py fails
when it is stale; regenerate with:

    uv run python scripts/export_languages.py
"""

import json
from pathlib import Path

from babel import Locale
from babel.localedata import locale_identifiers

OUT = Path(__file__).resolve().parents[1] / "src" / "clause" / "languages.json"


def languages() -> dict[str, list[str]]:
    """Code ("tr", "zh-Hant") to [English name, native name], for base languages and scripts."""
    table: dict[str, list[str]] = {}
    for ident in sorted(locale_identifiers()):
        parts = ident.split("_")
        # Base languages and script variants only ("sr_Latn"); regions are checked by format.
        if (
            ident == "root"
            or len(parts) > 2
            or (len(parts) == 2 and len(parts[1]) != 4)
        ):
            continue
        locale = Locale.parse(ident)
        english, native = locale.get_display_name("en"), locale.get_display_name(locale)
        if english and native:
            table[ident.replace("_", "-")] = [english, native]
    return table


def main() -> None:
    OUT.write_text(
        json.dumps(languages(), ensure_ascii=False, indent=0, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {OUT.relative_to(OUT.parents[2])}")


if __name__ == "__main__":
    main()
