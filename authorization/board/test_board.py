"""Standalone browser checks with synthetic responses. Run with python3 -B test_board.py."""
import datetime
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HTML = Path(__file__).with_name("index.html").read_text()
now = datetime.datetime.now(datetime.timezone.utc).isoformat()
screen = Path(tempfile.mkdtemp(prefix="authorization-board-"))


def example(n):
    return dict(
        scope="example.synthetic",
        event_id=f"event-{n:03}",
        workspace_id=f"worksp-{n%2}",
        project_id=f"project{n%2}",
        project_name="合成样本",
        issue_id=f"issue-{n}",
        issue_key=f"CLOU-{n}",
        issue_title="代表轮资格 · 隔离测试",
        issue_url=f"http://10.207.56.3:3000/cloud-work/issues/CLOU-{n}",
        level="L2",
        action="representative.register",
        purpose="c053_representative_only",
        at="2026-12-16T16:00:00Z",
        kind="execution",
        status="registered",
        remaining=1,
        execution_id="id-shared",
        reason=None,
        source="隔离样本",
    )


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 940})
    page.set_default_timeout(3500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    rows = [example(n) for n in reversed(range(37))]
    rows.append(dict(example(80), at="2026-12-18T00:00:00Z", status="expired", kind="ticket"))
    rows.append(
        dict(
            example(83),
            at="2026-12-19T00:00:00Z",
            level="L3",
            status="unknown",
            kind="decision",
            execution_id="id-unique",
            action="test.action",
            issue_url="javascript:alert(1)",
        )
    )
    response = dict(status=200, json=dict(events=rows, as_of=now, source="隔离样本", truncated=False))

    def handler(route):
        assert route.request.method == "GET"
        if route.request.url == "http://localhost/api/events":
            return route.fulfill(**response)
        assert route.request.url == "http://localhost/"
        route.fulfill(body=HTML, content_type="text/html; charset=utf-8")

    page.route("**/*", handler)
    page.goto("http://localhost/")
    page.wait_for_selector(".event")
    query = page.locator
    assert query("[role=tab]").count() == 3
    assert query(".key").first.inner_text() == "CLOU-83"
    query(".event summary").first.click()
    assert query(".event").first.locator("a").count() == 0
    assert "UNKNOWN" in query(".event").first.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=screen / f"screen-{width}.png")
    keys = query(".key").all_text_contents()
    query("#next").click()
    keys += query(".key").all_text_contents()
    assert len(keys) == len(set(keys)) == 39
    assert keys[:4] == ["CLOU-83", "CLOU-80", "CLOU-0", "CLOU-2"]
    query("#project").select_option("worksp-1/project1")
    query("#issue").fill("隔离")
    query("#level").select_option("L3")
    query("#action").select_option("test.action")
    query("#status").select_option("unknown")
    query("#execution").fill("unique")
    query("#start").fill("2026-12-19")
    query("#end").fill("2026-12-19")
    assert query(".key").all_text_contents() == ["CLOU-83"]
    query("#reset").click()
    query("#level").select_option("L1")
    assert "原生" in query("#empty").inner_text()
    query("#reset").click()
    query("#start").fill("2026-12-17")
    query("#end").fill("2026-12-17")
    assert "37 条" in query("#total").inner_text()

    def refresh():
        query("#refresh").click()
        page.wait_for_function("!document.getElementById('refresh').disabled")

    query("#reset").click()
    response["json"]["events"] = rows + [
        dict(example(i), project_id=f"proj-{i}", project_name=f"测试项目 {i}")
        for i in range(101,121)]
    refresh()
    query("#right").click()
    assert query("#tabs").evaluate("e=>e.scrollLeft") > 0
    query("#tabs").hover()
    page.mouse.wheel(0, 9000)
    page.wait_for_function("document.querySelector('#right').disabled")
    query("#left").click()
    tab = query("[aria-selected=true]")
    tab.press("End")
    last = tab.inner_text()
    assert len(query(".key").all_text_contents())==1
    refresh()
    assert tab.inner_text()==last
    tab.press("Home")
    tab.press("ArrowRight")
    assert query("#project").input_value()=="worksp-1/project1"
    assert tab.locator(".count").inner_text()=="19"
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=screen / f"tabs-{width}.png")
    query("#reset").click()
    response["json"]["events"] = [dict(example(3), authority="guard_signed", source_revision=2, logical_id="logical", source_id="source")]
    refresh()
    assert "Guard 签名原件" in query(".event dl").first.text_content()
    assert "project0" not in query("body").text_content()
    assert query(".event a").first.get_attribute("href").endswith("/CLOU-3")
    query("#inventory").click()
    assert "未知" in query("#empty").inner_text()
    assert "未采集" in query("#delegations").inner_text()
    response["json"]["delegations"]=[]
    refresh()
    assert "暂无委托" in query("#delegations").inner_text()
    response["json"]["delegations"]=[
        dict(example(3),delegate="委托甲",remaining=0,use_limit=1,reserved=1,consumed=0,evidence="x"*128,
             scope_kind="issue",executor="执行甲",reason_code="approve",parent_id="父委托甲",decision_id="逻辑甲"),
        dict(example(2),delegate="委托乙")]
    refresh()
    query("#tabs button").nth(1).click()
    assert query("#delegations details").count()==1
    query("#delegations summary").click()
    assert "委托甲" in query("#delegations").inner_text()
    assert "委托乙" not in query("#delegations").text_content()
    def delegation_fields():
        return dict(zip(query("#delegations dt").all_text_contents(),query("#delegations dd").all_text_contents()))

    fields=delegation_fields()
    assert [fields[k] for k in ("使用上限","占用","已用","剩余")]==["1","1","0","0"]
    assert [fields[k] for k in ("委托范围","执行人","原因代码","父委托号","逻辑授权号")]==[
        "任务","执行甲","approve","父委托甲","逻辑甲"]
    assert "单位" not in fields and "预算" not in fields
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=screen / f"delegations-{width}.png")
    row=response["json"]["delegations"][0]
    row.update(use_limit=None,reason_code="不得展示的正文")
    for flag,kind,label in [(None,"project","项目"),(True,"workspace","工作区")]:
        row.update(unmetered=flag,until_revoked=flag,scope_kind=kind)
        refresh()
        fields=delegation_fields()
        assert fields["委托范围"]==label
        assert fields["计次方式"]==("不计次" if flag else "UNKNOWN")
        assert fields["到期时间"]==("直至撤销" if flag else "UNKNOWN")
        assert fields["原因代码"]=="UNKNOWN"
        assert not set(fields).intersection({"使用上限","占用","已用","剩余","单位","预算"})
    query("#tabs button").first.click()
    response["json"]["delegations"]=[]
    entry=dict(example(3), action="media.publish", level="L3", permission="no_matching_grant", resource="样本", host="Mac", entry="登记", state="verified",
               verified_at=now, evidence="仅隔离验证", version="test")
    response["json"]["coverage"]=[entry,dict(entry,host="Windows",state="missing",permission="no_matching_grant",action="media.publish",level="L3")]
    response["json"]["events"]=[]
    refresh()
    assert "部分接入" in query("#viewTitle").inner_text()
    assert query(".entry").count()==2
    assert "未接入" in query(".entry").last.inner_text()
    assert "无匹配许可" in query(".entry").last.inner_text()
    assert "L3" in query(".entry").last.inner_text()
    query(".entry summary").first.click()
    assert "业务许可" in query(".entry").first.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=screen / f"coverage-{width}.png")
    query("#resource").fill("Windows")
    assert query(".entry").count()==1
    query("#history").click()
    response["json"]["events"]=[dict(example(3),kind="ticket",status="consumed",remaining=0)]
    refresh()
    query(".event summary").click()
    assert "业务结果" in query(".event").inner_text()
    assert "已消费" in query(".event").inner_text()
    assert "成功" not in query(".event").inner_text()
    for status in (403, 503):
        response["status"] = status
        refresh()
        assert "合成样本" not in query("body").text_content()
        assert ("权限不足" if status == 403 else "加载失败") in query("#empty").inner_text()
    response["status"] = 200
    response["json"].update(events=[],coverage=[], as_of="2025-01-01T00:00:00Z")
    refresh()
    assert "暂无记录" in query("#empty").inner_text()
    assert "过期" in query("#notice").inner_text()
    assert not errors, errors
    print(width, "PASS")
    page.close()


if __name__ == "__main__":
    print(screen)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (1360, 390):
            check(browser, width)
        browser.close()
