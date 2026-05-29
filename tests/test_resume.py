from jdclaw.resume import _resume_prompt


def test_resume_prompt_does_not_default_to_product_manager():
    prompt = _resume_prompt("候选人做过推荐算法、机器学习、PyTorch 项目")

    assert "不要默认其目标是产品经理" in prompt
    assert "role_competencies" in prompt
    assert "product_management_competencies" not in prompt
    assert "产品经理/互联网实习方向" not in prompt
