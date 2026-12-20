"""新建项目跳转回归：创建完成直接进对应工作室该项目第 1 步，不回项目列表。

实测 bug（2026-12-14）：工作室里点新建项目，创建后跳到项目列表，
还要自己找项目。根因：_openProjectForm 成功后写死 showPage('projects')。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
ADAPTER = adapter_source()


def _form_handler() -> str:
    start = ADAPTER.index("q('pfOk').onclick")
    return ADAPTER[start:start + 2600]


def test_create_opens_project_in_its_studio_step1():
    body = _form_handler()
    assert "createdPid = pid" in body
    assert "studioOfForm(body.form)" in body
    assert "state.step[studio] = 1" in body
    assert "await window.__openProject(createdPid, body.form)" in body


def test_create_does_not_land_on_project_list():
    body = _form_handler()
    # showPage('projects') 只允许出现在编辑保存分支（else），创建分支不得直达
    assert body.count("showPage('projects')") == 1
    assert body.index("if (createdPid)") < body.index("showPage('projects')")
