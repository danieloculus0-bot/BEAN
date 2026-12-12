"""Static contract for the shipped EZ-Office demo in BEAN Workshop."""
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "docs"
OFFICE = PAGES / "portfolio" / "ez-office"
TOOLS = ("writer", "sheets", "slides", "media", "mail")


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        # Resolve only actual local dependencies. Canonical, help and navigation
        # links are metadata/exit routes, not assets required for offline use.
        if tag == "link" and props.get("rel") in ("stylesheet", "icon", "manifest"):
            self.refs.append(props["href"])
        elif tag in ("script", "img") and "src" in props:
            self.refs.append(props["src"])


class ProjectCards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = 0

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag == "article" and "project" in props.get("class", "").split():
            self.count += 1


def test_office_demo_is_locally_complete_and_in_menu():
    page = (OFFICE / "index.html").read_text(encoding="utf-8")
    assert "<title>EZ-Office" in page
    assert 'href="../"' in page  # Back to Workshop, not BEAN agent integration
    assert 'src="shell.js?v=native-media-03"' in page
    assert 'src="lib/office-export.js?v=native-media-03"' in page
    assert 'src="lib/office-import.js?v=native-media-03"' in page
    assert (OFFICE / "lib/office-export.js").is_file()
    assert (OFFICE / "lib/office-import.js").is_file()
    assert 'href="styles.css?v=native-media-03"' in page
    assets = Assets()
    assets.feed(page)
    for path in assets.refs:
        assert not path.startswith(("http://", "https://")), path
        assert (OFFICE / path.partition("?")[0]).is_file(), path

    shell = (OFFICE / "shell.js").read_text(encoding="utf-8")
    assert 'script.src="apps/"+id+".js?v=native-media-03"' in shell
    assert "const disposers=[]" in shell
    for tool in TOOLS:
        assert f'data-tool="{tool}"' in page
        script = OFFICE / "apps" / f"{tool}.js"
        assert script.is_file()
        assert script.stat().st_size > 1000
        assert f'EZOffice.register("{tool}"' in script.read_text(encoding="utf-8")


def test_workshop_and_readme_link_office_source_without_retired_demo_routes():
    workshop = (PAGES / "portfolio" / "index.html").read_text(encoding="utf-8")
    homepage = (PAGES / "index.html").read_text(encoding="utf-8")
    projects = ProjectCards()
    projects.feed(workshop)
    assert projects.count > 0
    source = "https://github.com/danieloculus0-bot/EZ-Office"
    retired_demo = "https://danieloculus0-bot.github.io/BEAN/portfolio/ez-office/"
    # The owner retired public commercial demo links while retaining source/CI.
    assert f'href="{source}"' in workshop
    assert "Repository &amp; CI" in workshop
    assert 'href="ez-office/"' not in workshop
    assert retired_demo not in workshop
    assert "EZ-Office" in workshop
    assert f'<strong id="catalog-total">{projects.count}</strong><span>Catalogued projects</span>' in workshop
    assert "n===cards.length?" in workshop
    assert f'Showing all {projects.count} projects' in workshop
    assert "data-category=\"platform\" data-search=\"ez office" in workshop
    assert 'href="./portfolio/"' in homepage  # Workshop navigation remains available
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert source in readme
    assert retired_demo not in readme
    assert "DOCX/XLSX/PPTX" in readme
