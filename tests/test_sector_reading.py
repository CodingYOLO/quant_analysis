"""Render private sector pages without contacting the web server or calling a model."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

ENV = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1]/'app/web/templates'),autoescape=True)


@pytest.mark.parametrize('page',['concept','industry','diagnosis'])
def test_private_sector_reader(page):
    template=ENV.get_template(page+'.html')
    body=template.render(page=page)
    assert body.count('class="size-picker"')==1
    assert '--read:18px;--data:16px' in body
    assert 'astock.sector.readSize' in body
    assert 'class="size-picker"' not in template.render(page=page,share_mode=True)
    if page!='diagnosis':
        assert "analysis(d.analysis)" in body and "['https:','http:'].includes(url.protocol)" in body
        assert ".innerHTML" not in body.split('function analysis(text)')[1].split('</script>')[0]
    if shutil.which('node'):
        for code in re.findall('<script>(.*?)</script>',body,re.S):
            subprocess.run(['node','--check'],input=code,check=True,text=True)
