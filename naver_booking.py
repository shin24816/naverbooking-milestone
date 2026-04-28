"""
네이버 예약 자동화 스크립트 — 마일스톤소아청소년과
- 네이버 서버 시간 기준으로 일요일 오전 9시에 예약 페이지를 열고
- 빈 슬롯이 생기면 자동으로 클릭 시도
"""

import asyncio
import urllib.request
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

BOOKING_URL = "https://booking.naver.com/booking/13/bizes/635057"
KST = timezone(timedelta(hours=9))

CHILD_NAME = "신서하"

RETRY_INTERVAL = 0.3
PRELOAD_SECONDS = 10


def next_sunday_9am() -> datetime:
    today = datetime.now(tz=KST)
    days_until_sunday = (6 - today.weekday()) % 7
    if days_until_sunday == 0 and today.hour >= 9:
        days_until_sunday = 7
    return today.replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=days_until_sunday)


TARGET_TIME = next_sunday_9am()


def get_server_time_offset() -> float:
    """네이버 서버 시간과 로컬 시간의 차이(초)를 반환. 양수 = 서버가 앞서 있음."""
    try:
        req = urllib.request.Request(
            "https://booking.naver.com/",
            headers={"User-Agent": "Mozilla/5.0"}
        )
        local_before = datetime.now(tz=timezone.utc)
        with urllib.request.urlopen(req, timeout=3) as resp:
            local_after = datetime.now(tz=timezone.utc)
            date_header = resp.headers.get("Date")

        if not date_header:
            return 0.0

        server_time = parsedate_to_datetime(date_header)
        local_mid = local_before + (local_after - local_before) / 2
        offset = (server_time - local_mid).total_seconds()
        print(f"[시간] 서버 시간: {server_time.astimezone(KST).strftime('%H:%M:%S')} KST")
        print(f"[시간] 로컬 시간: {local_mid.astimezone(KST).strftime('%H:%M:%S')} KST")
        print(f"[시간] 오프셋: {offset:+.2f}초 (서버 기준으로 보정)")
        return offset
    except Exception as e:
        print(f"[경고] 서버 시간 조회 실패: {e} — 로컬 시간 사용")
        return 0.0


def now_server_synced(offset: float) -> datetime:
    return datetime.now(tz=KST) + timedelta(seconds=offset)


async def wait_until(target: datetime, offset: float):
    remaining = (target - now_server_synced(offset)).total_seconds()
    if remaining <= 0:
        return
    if remaining > PRELOAD_SECONDS + 5:
        print(f"[대기] 예약 오픈까지 {remaining:.0f}초 남음 ({target.strftime('%H:%M:%S')} KST 서버 기준)")
        await asyncio.sleep(remaining - PRELOAD_SECONDS - 5)

    remaining = (target - now_server_synced(offset)).total_seconds()
    while remaining > 0:
        print(f"  → {remaining:.3f}초 후 예약 시작...", end="\r")
        await asyncio.sleep(0.02)
        remaining = (target - now_server_synced(offset)).total_seconds()
    print("\n[시작] 9시 정각! 페이지 새로고침 중...")


async def try_click_available_slot(page, impo: bool = False) -> bool:
    """'국가 영유아 검진' 예약하기 링크를 클릭.
    impo=True: 예약 불가 상태의 링크(모든 태그)도 포함해 검색."""
    css = '[class*="link_desc_box"]' if impo else 'a[class*="link_desc_box"]'
    keyword = '예약 불가' if impo else '국가 영유아 검진'
    selector = await page.evaluate(f"""
        () => {{
            const links = Array.from(document.querySelectorAll('{css}'));
            if (!links.length) return null;
            const target = links.find(l => l.innerText.includes('{keyword}'));
            if (target) return links.indexOf(target);
            return 0;
        }}
    """)
    if selector is None:
        print("[실패] 링크를 찾지 못함")
        return False
    try:
        links = await page.query_selector_all(css)
        await links[selector].click()
        print(f"[클릭] 예약 링크 클릭 완료! (index {selector})")
        return True
    except Exception as e:
        print(f"[실패] 링크 클릭 실패: {e}")
        return False


async def fill_booking_form(page, skip_confirm: bool = False) -> bool:
    """추가 정보 폼 자동 입력."""
    try:
        await page.wait_for_selector('button.select_btn', timeout=5000)
    except Exception:
        print("[폼] 폼 렌더링 타임아웃")
        return False

    select_btns = await page.query_selector_all('button.select_btn')
    for btn in select_btns:
        await btn.click()
        await asyncio.sleep(0.3)
        clicked = await btn.evaluate("""
            el => {
                const container = el.closest('.form_select');
                if (!container) return null;
                const options = Array.from(container.querySelectorAll('button.select_item'));
                const match = options.find(b => {
                    const t = b.innerText.trim();
                    return t.startsWith('동의') || t === '확인' || t === '예';
                });
                if (match) { match.click(); return match.innerText.trim(); }
                return null;
            }
        """)
        if clicked:
            print(f"[폼] 드롭다운 '{clicked}' 선택")
        else:
            print("[폼] 드롭다운 옵션을 찾지 못함")
        await asyncio.sleep(0.2)

    textareas = await page.query_selector_all('textarea')
    if len(textareas) >= 1:
        await textareas[0].click()
        await textareas[0].fill(CHILD_NAME)
        print(f"[폼] 아이 이름 입력: {CHILD_NAME}")

    await asyncio.sleep(0.3)
    if skip_confirm:
        print("[테스트] '동의하고 예약하기' 생략 (--test-impo 모드)")
        return True
    try:
        await page.click('button:has-text("동의하고 예약하기")')
        confirmed = True
    except Exception:
        confirmed = False
    if confirmed:
        print("[완료] '동의하고 예약하기' 클릭! 예약 완료!")
    else:
        print("[주의] '동의하고 예약하기' 버튼을 찾지 못함 — 수동으로 눌러주세요.")
    return True


async def select_date_and_time(page, test: bool = False, log: bool = False) -> bool:
    """달력에서 날짜/시간 선택 → 다음단계 클릭.
    test=False: 가장 빠른 토요일 / test=True: 가장 빠른 날짜"""

    try:
        await page.wait_for_selector('td', timeout=5000)
    except Exception:
        print("[달력] 달력 렌더링 타임아웃")
        return False

    date_result = {'ok': False}
    for month_try in range(6):
        if test:
            date_result = await page.evaluate("""
                () => {
                    const dates = Array.from(document.querySelectorAll('[class*="calendar_date"]'))
                        .filter(el => el.className.trim() === 'calendar_date');
                    if (dates.length > 0) {
                        dates[0].click();
                        return { ok: true, date: dates[0].innerText.trim() };
                    }
                    return { ok: false };
                }
            """)
        else:
            date_result = await page.evaluate("""
                () => {
                    const dates = Array.from(document.querySelectorAll('[class*="calendar_date"]'))
                        .filter(el => el.className.trim() === 'calendar_date');
                    for (const date of dates) {
                        const td = date.closest('td');
                        if (!td) continue;
                        const cells = Array.from(td.parentElement.querySelectorAll('td'));
                        if (cells.indexOf(td) === 6) {
                            date.click();
                            return { ok: true, date: date.innerText.trim() };
                        }
                    }
                    return { ok: false };
                }
            """)
        if date_result['ok']:
            break
        if log:
            month_info = await page.evaluate("""
                () => {
                    const titleEl = document.querySelector('[class*="calendar_title"]');
                    const month = titleEl ? titleEl.innerText.trim() : '?';
                    const all = Array.from(document.querySelectorAll('[class*="calendar_date"]'));
                    const available = all
                        .filter(el => el.className.trim() === 'calendar_date')
                        .map(el => el.innerText.trim());
                    const unavailable = all
                        .filter(el => el.className.trim() !== 'calendar_date' && el.innerText.trim() !== '')
                        .map(el => {
                            const td = el.closest('td');
                            const col = td ? Array.from(td.parentElement.querySelectorAll('td')).indexOf(td) : -1;
                            return { date: el.innerText.trim(), cls: el.className.trim().replace('calendar_date', '').trim(), col };
                        });
                    return { month, available, unavailable };
                }
            """)
            unavail_items = [d for d in month_info['unavailable'] if d['col'] == 6] if not test else month_info['unavailable']
            unavail_str = ', '.join(f"{d['date']}일({d['cls']})" for d in unavail_items[:10])
            print(f"[달력] {month_info['month']}: 예약가능 {len(month_info['available'])}일 / 불가 {len(unavail_items)}일"
                  + (f" ({unavail_str})" if unavail_str else ""))
        next_clicked = await page.evaluate("""
            () => {
                const btn = document.querySelector('[data-click-code="calendar.nextmonth"]');
                if (btn) { btn.click(); return true; }
                return false;
            }
        """)
        if not next_clicked:
            print("[달력] 다음 달 버튼을 찾지 못함")
            break
        print(f"[달력] 이번 달 예약 없음 → 다음 달로 이동 ({month_try + 1}회)")
        await asyncio.sleep(0.5)

    if not date_result['ok']:
        print("[달력] 선택 가능한 날짜를 찾지 못함")
        return False
    print(f"[달력] {date_result['date']}일 클릭!")

    await asyncio.sleep(0.5)
    if log:
        all_time_slots = await page.evaluate("""
            () => Array.from(document.querySelectorAll(
                'button[class*="btn_time"], a[class*="btn_time"], li[class*="btn_time"]'
            )).map(el => ({ text: el.innerText.trim(), cls: el.className.trim() }))
        """)
        available_times = [t['text'] for t in all_time_slots if t['cls'] == 'btn_time']
        unavailable_times = [f"{t['text']}({t['cls'].replace('btn_time', '').strip()})" for t in all_time_slots if t['cls'] != 'btn_time']
        print(f"[시간] 예약가능: {', '.join(available_times) if available_times else '없음'}")
        if unavailable_times:
            print(f"[시간] 예약불가: {', '.join(unavailable_times[:15])}")

    slots = await page.query_selector_all('button.btn_time, a.btn_time, li.btn_time')
    time_result = None
    for slot in slots:
        cls = await slot.evaluate('el => el.className.trim()')
        if cls == 'btn_time':
            await slot.click()
            time_result = await slot.inner_text()
            break

    if not time_result:
        print("[시간] 시간 슬롯을 찾지 못함")
        return False
    print(f"[시간] {time_result} 선택!")

    await asyncio.sleep(0.8)
    btn = await page.query_selector('button.NextButton__btn_next__kfLFW')
    if not btn:
        print("[다음] 버튼을 찾지 못함")
        return False
    await btn.scroll_into_view_if_needed()
    await asyncio.sleep(0.3)
    try:
        await btn.click()
        print("[다음] '다음단계' 클릭!")
        return True
    except Exception as e:
        print(f"[다음] 클릭 실패: {e}")
        return False


async def main(test_impo: bool = False, target_time: datetime = None):
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print("[오류] Playwright가 설치되어 있지 않습니다.")
        print("아래 명령어로 설치하세요:")
        print("  pip install playwright")
        print("  playwright install chromium")
        return

    if test_impo:
        print("=" * 40)
        print("  테스트 모드 (--test-impo): 예약불가 링크 클릭, 최종 확인 생략")
        print("=" * 40)
    elif target_time:
        print("=" * 40)
        print(f"  시간 지정 테스트: {target_time.strftime('%H:%M:%S')} KST에 예약 시작")
        print("=" * 40)
    else:
        print("=" * 40)
        print(f"  실전 모드: {TARGET_TIME.strftime('%Y-%m-%d %H:%M:%S')} KST (일요일 9시)")
        print("=" * 40)

    offset = get_server_time_offset()

    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=r"C:\Users\shin2\Documents\My Projects\naver_booking_milestone\naver_chrome_profile",
            headless=False,
            no_viewport=True,
        )

        page = await browser.new_page()

        print(f"\n[준비] 예약 페이지 로딩: {BOOKING_URL}")
        await page.goto(BOOKING_URL, wait_until="domcontentloaded")
        print("[준비] 페이지 로드 완료.\n")

        if target_time:
            for i in range(5, 0, -1):
                print(f"  로그인 확인 후 {i}초 뒤 대기 시작...", end="\r")
                await asyncio.sleep(1)
            print(f"\n[대기] {target_time.strftime('%H:%M:%S')} KST까지 대기 중...")
            await wait_until(target_time, offset)
        elif not test_impo:
            print("네이버 로그인이 안 되어 있으면 지금 로그인하세요!")
            await wait_until(TARGET_TIME, offset)

        is_test = test_impo or bool(target_time)

        attempt = 0
        while True:
            attempt += 1
            print(f"[시도 {attempt}] 페이지 새로고침...")
            try:
                await page.reload(wait_until="domcontentloaded", timeout=5000)
            except Exception:
                pass

            link_css = '[class*="link_desc_box"]' if test_impo else 'a[class*="link_desc_box"]'
            try:
                await page.wait_for_selector(link_css, timeout=5000)
            except Exception:
                print("[대기] 링크 렌더링 타임아웃, 그냥 시도...")

            clicked = await try_click_available_slot(page, impo=test_impo)
            if clicked:
                await asyncio.sleep(1)
                # impo/test-time 모드: 가장 빠른 날짜 / 실전: 가장 빠른 토요일
                date_ok = await select_date_and_time(page, test=is_test, log=is_test)
                if date_ok:
                    await fill_booking_form(page, skip_confirm=test_impo)
                else:
                    print("[주의] 날짜/시간 자동 선택 실패 — 수동으로 진행하세요.")
                await asyncio.sleep(120)
                break

            if is_test:
                print("[테스트] 클릭 실패 — 셀렉터가 맞지 않습니다.")
                await asyncio.sleep(30)
                break

            print(f"[대기] 슬롯 없음. {RETRY_INTERVAL}초 후 재시도...")
            await asyncio.sleep(RETRY_INTERVAL)

            if attempt >= 30:
                print("[알림] 30회 시도 후 슬롯을 찾지 못했습니다. 수동으로 진행하세요.")
                await asyncio.sleep(120)
                break

        await browser.close()


if __name__ == "__main__":
    import sys
    TEST_IMPO_MODE = "--test-impo" in sys.argv

    TARGET_TIME_CUSTOM = None
    if "--test-time" in sys.argv:
        idx = sys.argv.index("--test-time")
        if idx + 1 < len(sys.argv):
            time_str = sys.argv[idx + 1]
            try:
                h, m, s = (int(x) for x in time_str.split(":"))
                today = datetime.now(tz=KST)
                TARGET_TIME_CUSTOM = today.replace(hour=h, minute=m, second=s, microsecond=0)
            except (ValueError, AttributeError):
                print(f"[오류] 시간 형식이 잘못되었습니다: '{time_str}'")
                print("       올바른 형식: --test-time HH:MM:SS  (예: --test-time 09:00:30)")
                sys.exit(1)
        else:
            print("[오류] --test-time 뒤에 시간을 입력하세요  (예: --test-time 09:00:30)")
            sys.exit(1)

    asyncio.run(main(test_impo=TEST_IMPO_MODE, target_time=TARGET_TIME_CUSTOM))
