from zipfile import ZipFile

from jdclaw.resume import _resume_prompt, extract_resume_text


def test_resume_prompt_does_not_default_to_product_manager():
    prompt = _resume_prompt("候选人做过推荐算法、机器学习、PyTorch 项目")

    assert "不要默认其目标是产品经理" in prompt
    assert "role_competencies" in prompt
    assert "product_management_competencies" not in prompt
    assert "产品经理/互联网实习方向" not in prompt


def test_extract_resume_text_reads_docx(tmp_path):
    docx = tmp_path / "resume.docx"
    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>候选人做过推荐算法</w:t></w:r></w:p>
    <w:p><w:r><w:t>熟悉 Python 和 PyTorch</w:t></w:r></w:p>
  </w:body>
</w:document>
"""
    with ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", document_xml)

    assert extract_resume_text(docx) == "候选人做过推荐算法\n熟悉 Python 和 PyTorch"
