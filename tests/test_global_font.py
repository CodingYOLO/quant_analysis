"""Signed-in typography. No site, database, remote scripts or user sessions needed."""
from pathlib import Path
import os
import re
import subprocess

from jinja2 import Environment, FileSystemLoader
import pytest


def render(template, **kwargs):
    env = Environment(loader=FileSystemLoader(Path("app/web/templates")), autoescape=True)
    return env.get_template(template + ".html").render(page=kwargs.pop("page", template), **kwargs)


@pytest.mark.parametrize("page", ["decision", "macro", "chat", "industry", "journal", "diary"])
def test_font_menu(page):
    doc = render(page, chat_models=[])
    for item in ("as-font", "as-font-init", "as-font-styles"):
        assert doc.count(f'id="{item}"') == 1
    nav = doc.split("<nav>", 1)[1].split("</nav>", 1)[0]
    assert re.findall(r'data-level="([a-z]+)"', nav) == ["original", "comfort", "large", "largest"]
    assert 'aria-label="调整全站字号"' in nav


@pytest.mark.parametrize("kwargs", [{"page": "share_login"}, {"share_mode": True, "page": "realtime"}])
def test_shared_font_isolation(kwargs):
    doc = render("base", **kwargs)
    assert "as-font" not in doc and "astock.site.font" not in doc


def test_browser_font(tmp_path):
    """Set ASTOCK_TEST_CHROME to run the optional isolated browser check."""
    browser = os.environ.get("ASTOCK_TEST_CHROME")
    if not browser:
        pytest.skip("requires ASTOCK_TEST_CHROME")
    doc = re.sub(r'<script(?! id="as-font-init")\b.*?</script>', '', render("base"), flags=re.S)
    doc = doc.replace("<head>", """<head><meta http-equiv="Content-Security-Policy"
        content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
        <style>.note {font-size:11px}</style>""")
    doc = doc.replace("</body>", """<script>
      const menu = document.getElementById('as-font');
      const probe = document.createElement('p');
      probe.className = 'note';
      document.body.append(probe);
      const pick = level => menu.querySelector('[data-level="'+level+'"]').click();
      const size = el => parseFloat(getComputedStyle(el).fontSize);
      const sizes = [];
      menu.open = true;
      for (const level of ['original','comfort','large','largest','original']) {
        pick(level);
        probe.innerHTML = '<span style="font-size: 13px">说明</span>';
        sizes.push(size(probe),size(probe.firstChild));
      }
      if (sizes.join() !== '11,13,14,15,16,17,18,19,11,13') throw Error('sizing');
      localStorage.setItem('astock.site.font.v1','large');
      window.dispatchEvent(new StorageEvent('storage',{key:'astock.site.font.v1'}));
      if (size(probe)!==16) throw Error('sync');
      document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
      if (menu.open) throw Error('dismiss');
      Object.defineProperty(window,'localStorage',{get(){throw Error('disabled')}});
      pick('largest');
      if (size(probe)!==18 || !menu.textContent.includes('限制')) throw Error('storage');
      document.body.dataset.checked='ok';
    </script></body>""")
    test = tmp_path / "check.html"
    test.write_text(doc, encoding="utf-8")
    out = subprocess.check_output([browser, "--headless", "--disable-background-networking",
                                   "--disable-sync", "--no-first-run", "--disable-extensions",
                                   f"--user-data-dir={tmp_path / 'profile'}", "--dump-dom", test.as_uri()],
                                  timeout=30, text=True)
    assert 'data-checked="ok"' in out
