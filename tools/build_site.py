"""Сайт: главная (site/pages/index.html, витрина с живым чатом и снимками), картинки site/img,
справка /help и /commands из guard/texts/guide.py. Сборка в site/public (её копирует веб-сервер, в git не лежит).

    python tools/build_site.py

Ссылки на бота короткие (/bot, /add, /support): куда они ведут, решает веб-сервер (deploy/site.sh), поэтому
юзернейм бота в страницу не зашит. Запускается сам при deploy/site.sh и deploy/update.sh."""

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from guard.texts import guide  # noqa: E402

import shutil  # noqa: E402

OUT = ROOT / "site" / "public"
PAGES = ROOT / "site" / "pages"
IMG = ROOT / "site" / "img"


# меню на всех страницах: на компьютере ссылки в шапке, на телефоне кнопка ☰
LINKS = [("/", "🏠 Главная"), ("/#look", "📸 Как выглядит"), ("/#can", "🛡 Что умеет"), ("/commands", "📋 Команды"),
         ("/help", "📖 Справка"), ("/bot", "🤖 Открыть бота"), ("/support", "🆘 Написать разработчику")]
MENU_CSS = """
html{scroll-padding-top:84px;scroll-behavior:smooth}
.mbtn{display:none;width:44px;height:44px;border-radius:12px;border:1px solid #33465b;background:transparent;color:#eef2f6;font-size:20px;cursor:pointer}
.mnav{display:flex;align-items:center;gap:20px;font-size:15px}.mnav a{color:#b9c6d3}.mnav a:hover{color:#fff;text-decoration:none}
.mpanel{display:none;position:fixed;left:0;right:0;top:64px;z-index:30;background:#10161e;border-bottom:1px solid #223042;padding:8px 20px 18px;box-shadow:0 20px 40px rgba(0,0,0,.5)}
.mpanel a{display:flex;align-items:center;min-height:50px;border-bottom:1px solid #1b2635;color:#eef2f6;font-size:17px;text-decoration:none}
.mpanel a.cta{justify-content:center;margin-top:12px;border:0;border-radius:14px;background:#ffb547;color:#1a1205;font-weight:700}
.mpanel.on{display:block}
.mcmd{display:none;align-items:center;gap:6px;height:44px;padding:0 14px;border-radius:12px;background:rgba(255,181,71,.14);border:1px solid rgba(255,181,71,.45);color:#ffb547;font-weight:700;font-size:15px;text-decoration:none;white-space:nowrap}
.mcmd:hover{text-decoration:none;background:rgba(255,181,71,.22)}
.mnav a.on{color:#ffb547}
@media (max-width:900px){.mnav{display:none}.mbtn{display:inline-flex;align-items:center;justify-content:center}.mcmd{display:inline-flex}}
"""
# меню закрывается после нажатия на пункт, по тапу мимо и по Esc
MENU_JS = """<script>(function(){var p=document.getElementById('mpanel'),b=document.querySelector('.mbtn');if(!p||!b)return;
function close(){p.classList.remove('on');b.setAttribute('aria-expanded','false');b.textContent='☰'}
b.addEventListener('click',function(e){e.stopPropagation();var on=p.classList.toggle('on');b.setAttribute('aria-expanded',on);b.textContent=on?'✕':'☰'});
p.addEventListener('click',function(e){if(e.target.closest('a'))close()});
document.addEventListener('click',function(e){if(p.classList.contains('on')&&!p.contains(e.target))close()});
document.addEventListener('keydown',function(e){if(e.key==='Escape')close()});
window.addEventListener('hashchange',close)})();</script>"""


def menu_html() -> str:
    nav = "".join(f'<a href="{h}">{esc(t.split(" ", 1)[1])}</a>' for h, t in LINKS[2:5])
    panel = "".join(f'<a href="{h}">{esc(t)}</a>' for h, t in LINKS) + '<a class="cta" href="/add">➕ Добавить в группу</a>'
    return (f'<nav class="mnav">{nav}</nav><a class="mcmd" href="/commands">📋 Команды</a>'
            '<button class="mbtn" type="button" aria-label="Меню" aria-expanded="false">☰</button>'
            f'<div class="mpanel" id="mpanel">{panel}</div>{MENU_JS}')


def commands_block() -> str:
    """Главная: разделы команд карточками, каждая ведёт в свой раздел на /commands."""
    cards = []
    for s in sorted((s for s in guide.SECTIONS if s.commands), key=lambda s: -len(s.commands)):
        n = len(s.commands)
        chips = "".join(f"<code>{esc(ru)}</code>" for ru, _, _ in s.commands[:4])
        more = f'<span class="more">+{n - 4}</span>' if n > 4 else ""
        cards.append(f'<a class="cc rv" href="/commands#{s.key}"><span class="cc-ico">{s.icon}</span>'
                     f'<span class="cc-t"><b>{esc(s.title)}</b><small>{n} {plural(n, "команда", "команды", "команд")}'
                     f' · {guide.WHO[s.who]}</small></span><span class="cc-go">›</span>'
                     f'<span class="cc-chips">{chips}{more}</span></a>')
    return "".join(cards)


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def section_html(s: guide.Section) -> str:
    points = "".join(f"<li>{esc(p)}</li>" for p in s.points)
    cmds = ""
    if s.commands:
        chips = "".join(
            f'<span class="cmd" title="{esc(what)}"><code>{esc(ru)}</code>' + (f'<i>{esc(lat)}</i>' if lat != ru else "")
            + "</span>" for ru, lat, what in s.commands)
        cmds = f'<div class="cmds"><b>Команды</b>{chips}</div>'
    see = ""
    if s.see:
        links = "".join(f'<a href="#{k}">{guide.BY_KEY[k].icon} {esc(guide.BY_KEY[k].title)}</a>'
                        for k in s.see if k in guide.BY_KEY)
        see = f'<div class="see">Смотрите также: {links}</div>'
    search = " ".join([s.title, s.lead, *s.points, *s.words, *(c for trio in s.commands for c in trio)])
    return f"""
<article class="sec" id="{s.key}" data-who="{s.who}" data-text="{esc(search.lower().replace('ё', 'е'))}">
  <header><span class="ico">{s.icon}</span><div><h3>{esc(s.title)}</h3><p class="lead">{esc(s.lead)}</p></div>
  <span class="who who-{s.who}">{guide.WHO[s.who]}</span></header>
  <ul>{points}</ul>{cmds}{see}
</article>"""


def build() -> str:
    sections = "".join(section_html(s) for s in guide.SECTIONS)
    steps = "".join(f'<li><span class="n">{i}</span><div><h4>{esc(t)}</h4><p>{esc(d)}</p></div></li>'
                    for i, (t, d) in enumerate(guide.QUICK_START, 1))
    roles = "".join(f"<tr><td>{icon} {esc(name)}</td><td>{esc(what)}</td></tr>" for icon, name, what in guide.ROLES)
    nav = "".join(f'<a href="#{s.key}">{s.icon} {esc(s.title.split(":")[0])}</a>' for s in guide.SECTIONS)
    page = PAGE.format(sections=sections, steps=steps, roles=roles, nav=nav, count=len(guide.SECTIONS))
    return page.replace("@@MENU_CSS@@", MENU_CSS).replace("@@MENU@@", menu_html())


def build_commands() -> str:
    """Страница /commands: все команды по разделам, поиск по странице."""
    style = PAGE[PAGE.index("<style>"):PAGE.index("</style>") + 8].replace("{{", "{").replace("}}", "}")
    head = PAGE[PAGE.index('<div class="top">'):PAGE.index("</div></div>") + 12].replace("{{", "{").replace("}}", "}")
    cards = []
    for s in guide.SECTIONS:
        if not s.commands:
            continue
        rows = "".join(
            f'<tr data-text="{esc((ru + " " + lat + " " + what).lower())}"><td><code>{esc(ru)}</code>'
            + (f'<br><i>{esc(lat)}</i>' if lat != ru else "") + f"</td><td>{esc(what)}</td></tr>"
            for ru, lat, what in s.commands)
        cards.append(f'<section class="sec cmdsec" id="{s.key}"><header><span class="ico">{s.icon}</span><div>'
                     f'<h3>{esc(s.title)}</h3><p class="lead">{guide.WHO[s.who]} · <a href="/help/#{s.key}">'
                     f'подробнее</a></p></div></header><table class="ct">{rows}</table></section>')
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Бакси Гард: все команды</title>
<meta name="description" content="Все команды Бакси Гарда по разделам: по-русски, латиницей и что делает каждая.">
<meta name="theme-color" content="#0f1720">
{style.replace("@@MENU_CSS@@", MENU_CSS)}
<style>.ct{{margin-top:12px;border:0;background:transparent}}.ct td{{border-top:1px solid #1f2c3a;padding:10px 8px}}
.ct td:first-child{{width:42%;font-weight:400}}.ct i{{font-style:normal;color:var(--mut);font-size:14px}}
.ct code{{color:#fff}}</style>
</head><body>
{head.replace("@@MENU@@", menu_html())}
<main class="wrap">
<section class="hero"><div class="kicker">Команды</div><h1>Все команды</h1>
<p>Пишутся в чате. У каждой русской есть латинская. Кого: ответом на сообщение, @username или ID. Время: 30m, 2h, 3d, 1w.</p></section>
<div class="finder"><div class="box"><label for="q">Найти команду</label>
<input id="q" type="search" placeholder="мут, бан, топ, капча…" autocomplete="off"><p class="found" id="found"></p></div></div>
{"".join(cards)}
<p class="empty" id="empty">Такой команды нет. Попробуйте: мут, бан, роль, топ.</p>
</main>
<footer><div class="wrap"><span>Бакси Гард</span><span><a href="/help">Справка</a> · <a href="/support">Написать разработчику</a></span></div></footer>
<script>
(function () {{
  var q = document.getElementById('q'), rows = [].slice.call(document.querySelectorAll('.ct tr')),
      secs = [].slice.call(document.querySelectorAll('.cmdsec')), found = document.getElementById('found'),
      empty = document.getElementById('empty');
  function apply() {{
    var t = q.value.trim().toLowerCase().replace(/ё/g, 'е').replace(/^[+/-]/, ''), n = 0;
    rows.forEach(function (r) {{ var ok = !t || r.getAttribute('data-text').replace(/ё/g, 'е').indexOf(t) !== -1; r.style.display = ok ? '' : 'none'; if (ok) n++; }});
    secs.forEach(function (s) {{ s.style.display = s.querySelector('tr:not([style*="none"])') ? '' : 'none'; }});
    found.textContent = t ? 'Найдено: ' + n : 'Всего команд: ' + n;
    empty.style.display = n ? 'none' : 'block';
  }}
  q.addEventListener('input', apply); apply();
}})();
</script>
</body></html>"""


PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Бакси Гард: справка</title>
<meta name="description" content="Справка по Бакси Гарду, модератору для Telegram-чатов: подключение, защита, капча, роли, команды, игры, профиль, перенос чата.">
<meta name="theme-color" content="#0f1720">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Crect width='24' height='24' rx='6' fill='%232f6fc0'/%3E%3Cpath d='M12 4l7 2.6V12c0 4.3-3 7-7 8-4-1-7-3.7-7-8V6.6z' fill='none' stroke='white' stroke-width='2'/%3E%3C/svg%3E">
<style>
:root{{--bg:#0f1720;--card:#17212b;--line:#263445;--text:#e8edf2;--mut:#93a3b5;--sub:#b7c4d1;--blue:#2f6fc0;--link:#6ab3f3;--green:#2e9b63}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}
body{{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}}
a{{color:var(--link);text-decoration:none}}a:hover{{text-decoration:underline}}
code{{font:14px/1.4 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}}
.wrap{{max-width:980px;margin:0 auto;padding:0 20px}}
.top{{position:sticky;top:0;z-index:5;background:rgba(15,23,32,.92);backdrop-filter:blur(8px);border-bottom:1px solid #1f2c3a}}
.top .wrap{{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:60px}}
.logo{{display:flex;align-items:center;gap:10px;color:var(--text);font-weight:700;font-size:18px}}
.logo i{{width:34px;height:34px;border-radius:10px;background:var(--blue);display:inline-flex;align-items:center;justify-content:center}}
.btn{{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 18px;border-radius:12px;background:var(--blue);color:#fff;font-weight:600;white-space:nowrap}}
.btn.ghost{{background:transparent;border:1px solid #33465b;color:var(--text)}}.btn:hover{{text-decoration:none;filter:brightness(1.1)}}
.hero{{padding:48px 0 28px}}
.hero .kicker{{color:var(--link);font-weight:700;font-size:13px;letter-spacing:.06em;text-transform:uppercase}}
.hero h1{{margin:8px 0 12px;font-size:clamp(36px,7vw,56px);line-height:1.05;letter-spacing:-.02em}}
.hero p{{margin:0 0 24px;color:var(--sub);font-size:18px;max-width:640px}}
.hero .acts{{display:flex;flex-wrap:wrap;gap:10px}}
.finder{{position:sticky;top:60px;z-index:4;background:var(--bg);padding:12px 0}}
.finder .box{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px}}
.finder label{{position:absolute;left:-9999px}}
.finder input{{width:100%;min-height:48px;border-radius:12px;border:1px solid #33465b;background:#0f1720;color:var(--text);padding:0 14px;font:16px Inter,system-ui,sans-serif}}
.tabs{{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;margin-top:10px;background:#131c26;border-radius:12px;padding:4px}}
.tabs button{{min-height:40px;border:0;border-radius:9px;background:transparent;color:var(--mut);font:600 14px Inter,system-ui,sans-serif;cursor:pointer}}
.tabs button[aria-pressed=true]{{background:var(--blue);color:#fff}}
.found{{margin:8px 2px 0;font-size:13px;color:var(--mut)}}
.where{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin:18px 0 8px}}
.where div{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px;border-top:3px solid var(--blue)}}
.where div+div{{border-top-color:var(--green)}}.where h3{{margin:0 0 6px;font-size:18px}}.where p{{margin:0;color:var(--sub);font-size:15px}}
h2{{font-size:26px;margin:40px 0 14px;letter-spacing:-.01em}}
.steps{{list-style:none;margin:0;padding:0;background:var(--card);border:1px solid var(--line);border-radius:16px}}
.steps li{{display:flex;gap:14px;padding:16px 18px;border-top:1px solid #1f2c3a}}.steps li:first-child{{border-top:0}}
.steps .n{{flex:0 0 32px;height:32px;border-radius:16px;background:var(--blue);display:flex;align-items:center;justify-content:center;font-weight:700}}
.steps h4{{margin:2px 0 2px;font-size:17px}}.steps p{{margin:0;color:var(--sub);font-size:15px}}
.chips{{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 6px}}
.chips a{{padding:6px 12px;border-radius:999px;background:var(--card);border:1px solid var(--line);color:var(--text);font-size:14px}}
.sec{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 18px 16px;margin:0 0 14px;scroll-margin-top:200px}}
.sec header{{display:flex;gap:12px;align-items:flex-start}}
.sec .ico{{flex:0 0 44px;height:44px;border-radius:12px;background:#1f3047;display:flex;align-items:center;justify-content:center;font-size:22px}}
.sec h3{{margin:0;font-size:20px}}.sec .lead{{margin:2px 0 0;color:var(--sub);font-size:15px}}
.sec header div{{flex:1;min-width:0}}
.who{{flex:0 0 auto;font-size:12px;padding:3px 9px;border-radius:999px;background:#1f3047;color:#a9cdf5}}
.who-user{{background:#173326;color:#8fe0b5}}.who-admin{{background:#3a2f12;color:#f0c86a}}
.sec ul{{margin:12px 0 0;padding-left:20px;color:#d3dde6}}.sec li{{margin:4px 0}}
.cmds{{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:12px}}
.cmds b{{font-size:13px;color:var(--mut);margin-right:4px}}
.cmd{{display:inline-flex;gap:6px;align-items:center;background:#131c26;border:1px solid #2a3a4d;border-radius:8px;padding:3px 8px}}
.cmd i{{font-style:normal;color:var(--mut);font-size:13px}}
.see{{margin-top:12px;font-size:14px;color:var(--mut)}}.see a{{margin-left:8px;white-space:nowrap}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden}}
th,td{{text-align:left;padding:12px 16px;border-top:1px solid #1f2c3a;vertical-align:top}}
th{{background:#131c26;color:var(--mut);font-size:13px;text-transform:uppercase;letter-spacing:.04em;border-top:0}}
td:first-child{{white-space:nowrap;font-weight:600}}td:last-child{{color:var(--sub)}}
.tip{{margin:28px 0;background:#13232f;border-left:4px solid var(--link);border-radius:12px;padding:16px 18px}}
.tip h3{{margin:0 0 4px;font-size:18px}}.tip p{{margin:0;color:var(--sub)}}
.empty{{display:none;text-align:center;color:var(--mut);padding:30px 0}}
footer{{border-top:1px solid #1f2c3a;margin-top:40px;padding:24px 0 40px;color:var(--mut);font-size:14px}}
footer .wrap{{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between}}
body.searching .static{{display:none}}
@@MENU_CSS@@
@media (max-width:560px){{.top .btn.ghost{{display:none}}.hero{{padding-top:32px}}td:first-child{{white-space:normal}}}}
</style>
</head>
<body>
<div class="top"><div class="wrap">
  <a class="logo" href="/"><i><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/></svg></i>Бакси Гард</a>
  <div style="display:flex;gap:14px;align-items:center">@@MENU@@<a class="btn ghost" href="/add">Добавить в группу</a></div>
</div></div>

<main class="wrap">
<section class="hero static">
  <div class="kicker">Справка</div>
  <h1>Бакси Гард</h1>
  <p>Модератор для Telegram-чатов: защита от спама и ботов, роли команды, игры со списком, профиль и свой ник.</p>
  <div class="acts"><a class="btn" href="/add">Добавить в чат</a><a class="btn ghost" href="/bot">Открыть бота</a></div>
</section>

<div class="finder"><div class="box">
  <label for="q">Найти команду или функцию</label>
  <input id="q" type="search" placeholder="Найти команду или функцию: капча, мут, перенос…" autocomplete="off">
  <div class="tabs" role="group" aria-label="Для кого">
    <button type="button" data-tab="all" aria-pressed="true">Все</button>
    <button type="button" data-tab="user" aria-pressed="false">Участнику</button>
    <button type="button" data-tab="admin" aria-pressed="false">Админу</button>
  </div>
  <p class="found" id="found">Показаны все разделы: {count}</p>
</div></div>

<div class="where static">
  <div><h3>👤 В личке бота</h3><p>Кнопки внизу: профиль и ник, настройки ваших чатов, справка, перенос чата, связь с разработчиком.</p></div>
  <div><h3>💬 В чате</h3><p>Команды модерации и игр, капча и приветствие новичков, профиль и активность участников.</p></div>
</div>

<section class="static"><h2>🚀 Быстрый старт</h2><ol class="steps">{steps}</ol></section>

<section><h2 class="static">📚 Разделы</h2>
  <nav class="chips static">{nav}</nav>
  <div id="list">{sections}</div>
  <p class="empty" id="empty">Ничего не нашлось. Попробуйте другое слово: капча, мут, роль, перенос.</p>
</section>

<section class="static"><h2>🔐 Роли и что они могут</h2>
  <table><thead><tr><th>Роль</th><th>Что доступно</th></tr></thead><tbody>{roles}</tbody></table>
</section>

<div class="tip static"><h3>💡 Команда не сработала?</h3>
  <p>Пишите команду отдельным сообщением. Для действий с человеком отвечайте на его сообщение. Бот выполняет команды
  только от тех, у кого есть роль в чате: админка в Telegram сама прав в боте не даёт.</p></div>
</main>

<footer><div class="wrap">
  <span>Бакси Гард · работает вместе с ботом Бакси</span>
  <span>Вопрос или ошибка: <a href="/support">написать разработчику</a></span>
</div></footer>

<script>
(function () {{
  var q = document.getElementById('q'), found = document.getElementById('found'), empty = document.getElementById('empty');
  var secs = Array.prototype.slice.call(document.querySelectorAll('.sec'));
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.tabs button'));
  var tab = 'all';
  var pre = new URLSearchParams(location.search).get('q');
  if (pre) q.value = pre;
  var names = {{all: 'все разделы', user: 'разделы для участника', admin: 'разделы для админа'}};
  function apply() {{
    var text = q.value.trim().toLowerCase().replace(/ё/g, 'е').replace(/^[\\/+-]/, '');
    var shown = 0;
    secs.forEach(function (s) {{
      var who = s.getAttribute('data-who');
      var okTab = tab === 'all' || who === tab || who === 'all';
      var okText = !text || s.getAttribute('data-text').indexOf(text) !== -1;
      s.style.display = okTab && okText ? '' : 'none';
      if (okTab && okText) shown++;
    }});
    document.body.classList.toggle('searching', !!text);
    empty.style.display = shown ? 'none' : 'block';
    found.textContent = text ? 'Найдено: ' + shown : 'Показаны ' + names[tab] + ': ' + shown;
  }}
  q.addEventListener('input', apply);
  tabs.forEach(function (b) {{
    b.addEventListener('click', function () {{
      tab = b.getAttribute('data-tab');
      tabs.forEach(function (x) {{ x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); }});
      apply();
    }});
  }});
  apply();
}})();
</script>
</body>
</html>
"""


def img_version() -> str:
    """Короткий отпечаток всех картинок: поменяли снимок, адрес с ?v= меняется, браузер берёт новый."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted(IMG.glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:8]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "help").mkdir(parents=True)
    shutil.copytree(PAGES, OUT, dirs_exist_ok=True)        # главная (и другие страницы)
    shutil.copytree(IMG, OUT / "img", dirs_exist_ok=True)  # картинки
    (OUT / "help" / "index.html").write_text(build(), encoding="utf-8")
    (OUT / "commands").mkdir()
    (OUT / "commands" / "index.html").write_text(build_commands(), encoding="utf-8")
    home = (OUT / "index.html").read_text(encoding="utf-8")
    ver = img_version()
    home = home.replace(".webp'", f".webp?v={ver}'").replace('.webp"', f'.webp?v={ver}"')
    home = home.replace("<!--COMMANDS-->", commands_block())
    (OUT / "index.html").write_text(home.replace("/*MENU_CSS*/", MENU_CSS).replace("<!--MENU-->", menu_html()),
                                    encoding="utf-8")
    (OUT / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    print(f"site/public: главная и справка ({len(guide.SECTIONS)} разделов)")


if __name__ == "__main__":
    main()
