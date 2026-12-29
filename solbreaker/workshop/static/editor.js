import {Viewer} from './viewer.js';

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const roles = ['chassis','hull','turret','gun'];
const transformKeys = ['dx','dy','dz','yaw','pitch','roll','scale'];
const tiers = ['','I','II','III','IV','V','VI','VII','VIII','IX','X','XI'];
const strings = {
    app:['3D-мастерская','3D workshop'], open:['Открыть рецепт','Open recipe'],
    save:['Сохранить рецепт','Save recipe'], download:['Скачать .sbpack','Download .sbpack'],
    install:['Собрать и установить','Build and install'], write:['Собрать в папку','Build to folder'],
    assembly:['Сборка','Assembly'], whole:['Взять за основу','Use as base'], wholeShort:['За основу','Base'],
    chassis:['Ходовая','Chassis'], hull:['Корпус','Hull'], turret:['Башня','Turret'], gun:['Орудие','Gun'],
    fixed:['Без башни · каземат','Turretless · casemate'], pivot:['Крепление орудия','Gun mount'],
    extras:['Детали','Attachments'], add:['Добавить деталь','Add attachment'],
    extra:['Деталь','Attachment'], parent:['Привязка','Attach to'], remove:['Убрать деталь','Remove attachment'],
    visual:['Декоративная деталь. На броню и массу не влияет.','Cosmetic only. No effect on armor or weight.'],
    ground:['Ходовая стоит на грунте. Для смещения всей надстройки выбери корпус.',
            'The chassis stays on the ground. Select the hull to move the superstructure.'],
    fixedInfo:['Скрытая точка крепления с ограниченным поворотом орудия.',
               'Hidden mount with limited gun traverse.'],
    side:['Сбоку','Side'], top:['Сверху','Top'], front:['Спереди','Front'], fit:['Вписать модель','Fit to view'],
    gridToggle:['Сетка и тень','Grid and shadow'], guide:['СКМ/ЛКМ · орбита   Shift+СКМ · сдвиг   G/R/S + X/Y/Z + цифры   . · фокус',
                                                       'MMB/LMB · orbit   Shift+MMB · pan   G/R/S + X/Y/Z + num   . · focus'],
    gizmoMove:['Перемещение (G)','Move (G)'], gizmoRotate:['Поворот (R)','Rotate (R)'],
    gizmoScale:['Масштаб (S)','Scale (S)'], gizmoNone:['Тест наведения и хода (V)','Test aim & drive (V)'],
    gizmoSnap:['Привязка к шагу (Ctrl)','Snap to step (Ctrl)'], random:['Случайная сборка','Randomize build'], randomShort:['Случайный','Random'],
    carousel:['Карусель','Carousel'], team:['Команды','Team list'], icons:['Иконки в игре','In-game icons'],
    auto:['Авто','Auto'], camera:['С этого ракурса','Current view'], fallback:['Использовать иконки корпуса','Use hull icons'],
    pose:['Монтаж','Assembly'], stats:['ТТХ','Stats'], names:['Название','Names'], variant:['Модуль','Module'],
    move:['Смещение','Position'], angles:['Поворот','Rotation'], scale:['Масштаб','Scale'],
    yaw:['Курс','Yaw'], pitch:['Тангаж','Pitch'], roll:['Крен','Roll'],
    dx:['Вправо','Right'], dy:['Вверх','Up'], dz:['Назад','Back'],
    performance:['Характеристики','Specifications'], firepower:['Вооружение','Armament'],
    stabilization:['Стабилизация','Stabilization'],
    mobility:['Подвижность','Mobility'], armor:['Живучесть и броня','Survivability & armor'],
    statsInfo:['Базовые ТТХ без бонусов экипажа и оборудования. Переключатель выше позволяет править каждый тип снаряда отдельно.',
               'Base stats before crew and equipment bonuses. Use the shell switcher above to edit each round separately.'],
    shellAP:['ББ','AP'], shellAPCR:['БП','APCR'], shellHEAT:['КС','HEAT'], shellHE:['ОФ','HE'], shellATGM:['ПТУР','ATGM'],
    crewReload:['Экипаж 100% без оборудования','100% crew, no equipment'],
    dpmLabel:['Расчётный ДПМ (база)','Estimated DPM (base)'],
    pwrLabel:['Удельная мощность','Power-to-weight'],
    hp:['Прочность','Hit points'], armorScale:['Множитель брони','Armor multiplier'],
    viewRange:['Обзор','View range'], tierStat:['Уровень','Tier'],
    damage:['Разовый урон','Damage'], moduleDamage:['Урон по модулям','Module damage'],
    penetration:['Пробитие','Penetration'], caliber:['Калибр','Caliber'],
    reload:['Перезарядка','Reload'], clipCount:['Снарядов в барабане','Clip size'],
    clipInterval:['КД внутри барабана','Intra-clip'], ammo:['Боекомплект','Ammo capacity'],
    aim:['Сведение','Aim time'], dispersion:['Разброс','Dispersion'],
    shellSpeed:['Скорость снаряда','Shell speed'], depression:['Склонение','Depression'],
    elevation:['Возвышение','Elevation'], yawLimit:['УГН (±)','Gun traverse (±)'],
    moveDispersion:['В движении','Moving dispersion'], turretDispersion:['Поворот башни','Turret dispersion'],
    maxSpeedFwd:['Вперёд','Forward speed'], maxSpeedRev:['Назад','Reverse speed'],
    enginePower:['Мощность','Power'], mass:['Масса','Weight'], terrainScale:['Грунт (сопротивление)','Terrain resistance'],
    hullSpeed:['Поворот корпуса','Hull traverse'], turretSpeed:['Поворот башни','Turret traverse'],
    m:['м','m'], mm:['мм','mm'],s:['с','s'], ms:['м/с','m/s'], kmh:['км/ч','km/h'], ps:['л. с.','hp'], dps:['°/с','°/s'],
    t:['т','t'], x:['×','×'], pcs:['шт','rds'], dpmUnit:['ед/мин','/min'], pwrUnit:['л.с./т','hp/t'],
    localization:['В игре','In game'], name:['Название','Name'], description:['Описание','Description'],
    undo:['Отменить','Undo'],reset:['Сбросить','Reset'],replace:['Заменить','Replace'],rename:['Переименовать','Rename'],
    clear:['Сбросить фильтры','Clear filters'],anyNation:['Все нации','All nations'], anyKind:['Все классы','All classes'],
    anyTier:['Все уровни','All tiers'], search:['Поиск по названию или коду','Search by name or ID'],
    found:['Найдено','Results'],empty:['Совпадений нет','No matching vehicles'], close:['Закрыть','Close'],
    ussr:['СССР','USSR'], usa:['США','USA'], germany:['Германия','Germany'], china:['Китай','China'], uk:['Великобритания','UK'],
    france:['Франция','France'], european:['Европа','Europe'], other:['Сборная','Hybrid'], japan:['Япония','Japan'],
    lightTank:['Лёгкий танк','Light tank'], mediumTank:['Средний танк','Medium tank'], heavyTank:['Тяжёлый танк','Heavy tank'],
    'AT-SPG':['ПТ-САУ','Tank destroyer'], SPG:['САУ','SPG'], source:['Доноров','Donors'],
    opening:['Читаю каталог Blitz…','Reading Blitz catalogue…'], reading:['Загружаю модель…','Loading model…'],
    compiling:['Собираю .sbpack…','Building .sbpack…'], installed:['Установлено в Solbreaker','Installed in Solbreaker'],
    restart:['Запусти локальный сервер заново, чтобы обновить ангар.','Restart the local server to refresh your garage.'],
    stored:['Пак сохранён','Pack saved'], ready:['Рецепт загружен','Recipe loaded'],
    invalid:['Проверь выделенные поля и названия.','Check highlighted fields and names.'],
    limit:['Допускается JSON до 16 КБ.','Choose a JSON file up to 16 KB.'],
    unavailable:['WebGL 2 недоступен. Для сборки будут использованы иконки корпуса.',
                 'WebGL 2 unavailable. The build will use hull icons.'],
    connection:['Нет связи с мастерской. Проверь, что она открыта в лаунчере.',
                'Workshop unavailable. Check that the launcher is still running.'],
    textureWarning:['Некоторые текстуры недоступны для превью.','Some preview textures are unavailable.'],
    noVehicles:['В клиенте нет подходящих доноров.','No compatible donor vehicles in this client.'],
    autoFixed:['У этого донора нет вращающейся башни. Используется каземат.',
               'This donor has no rotating turret. Using a casemate.'],
    noGunArmor:['Для каземата нужно орудие с моделью брони. Выбери другой вариант или донора.',
                'A casemate needs a gun with collision armor. Choose another gun or variant.'],
    armorMissing:['В файлах донора не указана толщина брони. Выбери другой вариант или донора.',
                  'Missing armor thickness. Choose another variant or donor.'],
    extraKind:['Тип детали','Attachment type'], donor:['Выбор донора','Choose a donor'],
    changeLanguage:['Switch to English','Переключить на русский'],
    captureFailed:['Не удалось снять иконку. Выбери иконки корпуса или обнови страницу.',
                   'Icon capture failed. Use hull icons or reload the page.'],
};
let lang = 'ru', session, tanks = [], index, recipe, viewer, meshes, selected = 2, tab = 'pose', shellTab = 0;
let proof, timer, errorTimer, choice, busy = false, focusStart, gizmo;
const history = [], meshCache = new Map();
const tr = key => strings[key]?.[lang === 'ru' ? 0 : 1] ?? key;
const nameOf = key => index.get(key)?.names[lang] || key;
const fixed = () => recipe.turret.none;
const specs = () => [...roles.map(k => recipe[k]),...recipe.extras];
const current = () => specs()[selected];
const slot = i => roles[i] ?? specs()[i].part;
const label = i => i === 2 && fixed() ? tr('pivot') : tr(slot(i));
const portrait = key => '/api/portrait?tank=' + encodeURIComponent(key);
const clone = obj => structuredClone(obj);

function el(tag, className = '', text = '') {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}
function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const use = document.createElementNS(svg.namespaceURI,'use');
    use.setAttribute('href','#svg-'+name);
    svg.append(use);
    return svg;
}
function title(button, text) {
    button.title = text;
    button.setAttribute('aria-label', text);
}
function options(control, choices, value) {
    control.replaceChildren(...choices.map(([id,text]) => new Option(text,id)));
    control.value = value;
}
function notify(text, error = false) {
    clearTimeout(errorTimer);
    $('message').textContent = text;
    $('notice').classList.toggle('error',error);
    $('notice').hidden = false;
    if (!error) errorTimer = setTimeout(() => $('notice').hidden = true, 6200);
}
function failure(e) {
    if (e.message.startsWith('Missing armor material') && lang === 'ru') {
        return notify(tr('armorMissing')+' '+e.message.split(' of ').pop().split('. ')[0],true);
    }
    notify(e instanceof TypeError && e.message.includes('fetch') ? tr('connection') : e.message, true);
}
function setBusy(task) {
    busy = Boolean(task);
    $('loading').hidden = !busy;
    $('task').textContent = task ? tr(task) : '';
    for (const zone of ['parts','inspector','proof','views','rename']) $(zone).inert = busy;
    for (const k of ['open','save','download','install','lang','random']) $(k).disabled = busy;
    $('stage').setAttribute('aria-busy',String(busy));
}
async function request(path, body) {
    const opts = body === undefined ? {} : {
        method:'POST',
        headers:{'Content-Type':'application/json','X-Workshop-Token':session.token},
        body:typeof body === 'string' ? body : JSON.stringify(body),
    };
    const response = await fetch('/api/'+path,opts);
    if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        throw Error(problem.error || 'HTTP '+response.status);
    }
    return response;
}
async function get(path, body) {
    return (await request(path, body)).json();
}
function updateLabels() {
    document.documentElement.lang = lang;
    document.title = 'Solbreaker · '+tr('app');
    for (const node of all('[data-i]')) node.textContent = tr(node.dataset.i);
    $('lang').textContent = $('lang').lang = lang === 'ru' ? 'EN' : 'RU';
    title($('lang'),tr('changeLanguage'));
    if (!session.install) $('install').querySelector('span').textContent = tr('write');
    for (const id of ['fit','gridToggle','remove','open','save','download','rename','replace','random']) title($(id),tr(id));
    for (const [sel,key] of [['[data-gizmo="move"]','gizmoMove'],['[data-gizmo="rotate"]','gizmoRotate'],
                             ['[data-gizmo="scale"]','gizmoScale'],['[data-gizmo="none"]','gizmoNone'],['#snapToggle','gizmoSnap']]) {
        const b = document.querySelector(sel);
        if (b) title(b, tr(key));
    }
    for (const id of ['dismiss','hide']) title($(id),tr('close'));
    $('source').textContent = 'Blitz 11.22  ·  '+tr('source')+' '+tanks.length;
    $('search').placeholder = tr('search');
    for (const [id,label,key] of [['nation','anyNation','nation'],['kind','anyKind','class'],['tier','anyTier','tier']]) {
        const control = $(id);
        const keys = [...new Set(tanks.map(t => t[key]))];
        if (key === 'tier') keys.sort((a,b) => a-b);
        const filters = keys.map(k => [k,key === 'tier' ? tiers[k] : tr(k)]);
        options(control,[['',tr(label)],...filters],control.value);
        control.setAttribute('aria-label',tr(label));
    }
}
function remember(doc = recipe, picked = selected) {
    if (!doc) return;
    history.push([clone(doc),picked]);
    if (history.length > 50) history.shift();
    $('undo').disabled = false;
}
function metadata() {
    const h = index.get(recipe.hull.tank);
    $('type').textContent = [tr(h.nation),tiers[h.tier],tr(fixed() ? 'AT-SPG' : h.class)].join('   /   ');
    $('title').textContent = (lang === 'ru' ? recipe.title : recipe.titleEn) || tr('name');
    if (viewer?.dimensions) {
        const [w,h,l] = viewer.dimensions;
        $('dims').textContent = [l,w,h].map(v=>v.toFixed(2)).join(' × ')+' '+tr('m');
    }
}
function thumbnail(key,lazy = false) {
    const image = new Image();
    image.alt = '';
    if (lazy) image.loading = 'lazy';
    image.src = portrait(key);
    image.onerror = () => image.hidden = true;
    return image;
}

function modules() {
    $('modules').replaceChildren();
    $('extras').replaceChildren();
    for (const [i,spec] of specs().entries()) {
        const row = el('div','module'+(i === selected ? ' active' : ''));
        const pick = el('button','pick'), info = el('span');
        info.append(el('small','',label(i)),el('strong','',nameOf(spec.tank)));
        pick.append(thumbnail(spec.tank),info);
        pick.onclick = () => {
            selected = i;
            showTab('pose');
            renderPanel();
        };
        pick.ondblclick = () => openPicker(i);
        const swap = el('button','swap');
        title(swap,tr('replace')+' · '+label(i));
        swap.append(icon('swap'));
        swap.onclick = () => openPicker(i);
        row.append(pick,swap);
        $(i<4 ? 'modules' : 'extras').append(row);
    }
    $('fixed').checked = fixed();
    $('extraCount').textContent = recipe.extras.length+' / 6';
    $('add').disabled = recipe.extras.length >= 6;
}

function showTab(next) {
    tab = next;
    for (const button of all('[data-tab]')) {
        const active = button.dataset.tab === next;
        button.classList.toggle('active',active);
        button.setAttribute('aria-pressed',String(active));
        $(button.dataset.tab).hidden = !active;
    }
    document.querySelector('.scroll').scrollTop = 0;
    $('reset').disabled = next === 'names';
}
function group(parent,key,symbol) {
    const section = el('section'), heading = el('h3');
    if (symbol) heading.append(icon(symbol));
    heading.append(tr(key));
    section.append(heading);
    parent.append(section);
    return section;
}
function poseChanged() {
    viewer?.place(recipe);
    metadata();
    proof = null;
    clearTimeout(timer);
    timer = setTimeout(() => capture(false),260);
}
function numeric(parent, key, initial, unit, kind, value, labelKey = null, maxOverride = null) {
    const stat = kind === 'stat';
    const [min,limit,integer] = (stat ? session.stats : session.transforms)[key];
    const max = maxOverride ?? (key === 'shellSpeed' ? Math.min(limit, meshes[3].maxShellSpeed ?? limit) : limit);
    const range = stat ? null : el('input'), box = el('input');
    const axis = ['dx','dy','dz'].includes(key) ? key[1] : '';
    const row = el('div','field '+kind);
    const lkey = labelKey || (key === 'tier' ? 'tierStat' : key);
    const caption = el('label',axis,axis ? axis.toUpperCase() : tr(lkey));
    caption.htmlFor = box.id = 'field-'+key;
    if (kind !== 'size') row.append(caption);
    const name = tr(key)+' ('+min+' … '+max+')';
    function changed(next) {
        if (stat) {
            if (next === initial) delete recipe.stats[key];
            else recipe.stats[key] = next;
        } else {
            current()[key] = next;
            poseChanged();
        }
        box.classList.toggle('changed',next !== initial);
    }
    function begin() {focusStart = clone(recipe);}
    function commit() {
        if (focusStart && JSON.stringify(focusStart) !== JSON.stringify(recipe)) remember(focusStart);
        focusStart = null;
    }
    if (range) {
        Object.assign(range,{type:'range',min,max,step:kind === 'angle' ? .5 : .01,value});
        range.oninput = () => {
            if (!focusStart) begin();
            box.value = range.value;
            changed(range.valueAsNumber);
        };
        range.onchange = commit;
        title(range,name);
        row.append(range);
    }
    Object.assign(box,{type:'number',min,max,step:integer ? 1 : 'any',value,required:true});
    title(box,name);
    box.classList.toggle('changed',value !== initial);
    box.oninput = () => {
        if (!focusStart) begin();
        if (!box.validity.valid) return;
        if (range) range.value = box.value;
        changed(box.valueAsNumber);
    };
    box.onchange = commit;
    box.onblur = () => {
        commit();
        if (!box.validity.valid) {
            notify(tr('invalid')+' '+name,true);
            box.value = stat ? recipe.stats[key] ?? initial : current()[key];
        }
    };
    row.append(box,el('span','',unit));
    parent.append(row);
    if (key === 'reload' && meshes[1].loaderFactor) {
        const readout = el('output','calibrated');
        readout.id = 'crew-reload';
        readout.htmlFor.add(box.id);
        const duration = el('b');
        const format = new Intl.NumberFormat(lang,{minimumFractionDigits:2,maximumFractionDigits:2});
        function refresh() {
            duration.textContent = box.validity.valid ?
                format.format(box.valueAsNumber / meshes[1].loaderFactor)+' '+unit : '—';
        }
        readout.append(tr('crewReload'),duration);
        box.addEventListener('input',refresh);
        box.addEventListener('blur',refresh);
        parent.append(readout);
        refresh();
    }
}

function poseFields() {
    const spec = current(), role = slot(selected);
    $('moduleName').textContent = label(selected);
    $('donor').textContent = nameOf(spec.tank);
    $('remove').hidden = $('parents').hidden = selected < 4;
    const variants = meshes[selected].variants;
    $('variants').hidden = variants.length <= 1 || selected === 2 && fixed();
    options($('variant'),variants.map((v,i) => [i,(i+1)+' · '+v.replaceAll('_',' ').trim()]),spec.variant);
    options($('parent'),roles.filter(k => !fixed() || k !== 'turret').map(k => [k,tr(k)]),spec.parent || 'hull');
    const panel = $('transforms');
    panel.replaceChildren();
    if (selected !== 0) {
        const move = group(panel,'move','move');
        for (const key of ['dx','dy','dz']) numeric(move,key,0,tr('m'),'axis',spec[key]);
        const angles = group(panel,'angles','reset');
        for (const key of ['yaw','pitch','roll']) numeric(angles,key,0,'°','angle',spec[key]);
    }
    numeric(group(panel,'scale','expand'),'scale',1,'×','size',spec.scale);
    $('mountInfo').textContent = selected >= 4 ? tr('visual') :
        role === 'chassis' ? tr('ground') : selected === 2 && fixed() ? tr('fixedInfo') : '';
}
function shellLabel(kind, idx) {
    const map = {
        ARMOR_PIERCING: ['shellAP', '#c9d4e0'],
        ARMOR_PIERCING_CR: ['shellAPCR', '#ffd166'],
        HOLLOW_CHARGE: ['shellHEAT', '#ff8c61'],
        HIGH_EXPLOSIVE: ['shellHE', '#ff6b6b'],
        ATGM: ['shellATGM', '#a78bfa'],
    };
    const [k, color] = map[kind] || [null, '#9b98a8'];
    return [k ? tr(k) : `#${idx + 1}`, color];
}
function statsFields() {
    const panel = $('values');
    panel.replaceChildren();
    const [c,h,t,g] = meshes.map(m=>m.stats);
    const yawBase = fixed() ? Math.min(h.yawLimit ?? 10, 180) : (t.yawLimit ?? 180);
    const shells = g.shells?.length ? g.shells : [{
        kind: 'ARMOR_PIERCING', damage: g.damage, moduleDamage: g.moduleDamage ?? 100,
        penetration: g.penetration, caliber: g.caliber ?? 100, shellSpeed: g.shellSpeed, maxSpeed: meshes[3].maxShellSpeed ?? null,
    }];
    if (shellTab >= shells.length) shellTab = 0;

    // 1. Survivability & Armor
    const armorSec = group(panel, 'armor');
    for (const [k,[base,unit]] of Object.entries({
        hp:[h.hullHp + (fixed() ? h.turretHp : t.turretHp),''],
        armorScale:[1,'x'],
        viewRange:[fixed() ? (h.viewRange ?? 250) : (t.viewRange ?? 250),'m'],
        tier:[h.tier ?? 10,''],
    })) numeric(armorSec,k,base,tr(unit),'stat',recipe.stats[k] ?? base);

    // 2. Firepower + Per-Shell Switcher
    const fireSec = group(panel, 'firepower');
    const shellHolder = el('div');
    const renderShell = () => {
        shellHolder.replaceChildren();
        const s = shells[shellTab];
        const pfx = shellTab === 0 ? '' : `s${shellTab}_`;
        const rows = [
            ['damage', s.damage, ''],
            ['moduleDamage', s.moduleDamage, ''],
            ['penetration', s.penetration, 'mm'],
            ['caliber', s.caliber, 'mm'],
            ['shellSpeed', s.shellSpeed, 'ms', s.maxSpeed],
        ];
        for (const [k, base, unit, maxOv] of rows) {
            const fullKey = pfx + k;
            numeric(shellHolder, fullKey, base, tr(unit), 'stat', recipe.stats[fullKey] ?? base, k, maxOv ?? null);
        }
        $('field-' + pfx + 'damage')?.addEventListener('input', calcDpm);
    };
    if (shells.length > 1) {
        const tabs = el('div', 'shellTabs');
        shells.forEach((s, idx) => {
            const [name, col] = shellLabel(s.kind, idx);
            const pfx = idx === 0 ? '' : `s${idx}_`;
            const edited = ['damage','moduleDamage','penetration','caliber','shellSpeed'].some(k => (pfx + k) in recipe.stats);
            const btn = el('button', (idx === shellTab ? 'active' : '') + (edited ? ' edited' : ''));
            const dot = el('i');
            dot.style.background = col;
            btn.append(dot, `${idx + 1} · ${name}`);
            btn.onclick = () => {
                shellTab = idx;
                for (const [j, b] of [...tabs.children].entries()) b.classList.toggle('active', j === shellTab);
                renderShell();
                calcDpm();
            };
            tabs.append(btn);
        });
        fireSec.append(tabs);
    }
    fireSec.append(shellHolder);

    for (const [k,[base,unit]] of Object.entries({
        reload:[g.reload,'s'],
        clipCount:[g.clipCount ?? 1,'pcs'], clipInterval:[g.clipInterval ?? 2,'s'],
        ammo:[g.ammo ?? 40,'pcs'],
        aim:[g.aim,'s'], dispersion:[g.dispersion,'m'],
        depression:[g.depression,'°'], elevation:[g.elevation,'°'], yawLimit:[yawBase,'°'],
    })) numeric(fireSec,k,base,tr(unit),'stat',recipe.stats[k] ?? base);

    const dpmRow = el('output','calibrated');
    const dpmVal = el('b');
    dpmRow.append(tr('dpmLabel'), dpmVal);
    function calcDpm() {
        const s = shells[shellTab];
        const pfx = shellTab === 0 ? '' : `s${shellTab}_`;
        const dmg = +($('field-' + pfx + 'damage')?.value || recipe.stats[pfx + 'damage'] || s.damage);
        const rel = +($('field-reload')?.value || g.reload);
        const clip = Math.max(1, +($('field-clipCount')?.value || g.clipCount || 1));
        const intra = Math.max(.1, +($('field-clipInterval')?.value || g.clipInterval || 2));
        const cycle = rel + (clip - 1) * intra;
        const dpm = cycle > 0 ? Math.round((dmg * clip / cycle) * 60) : 0;
        dpmVal.textContent = dpm ? dpm.toLocaleString(lang) + ' ' + tr('dpmUnit') : '—';
    }
    renderShell();
    for (const id of ['field-reload','field-clipCount','field-clipInterval']) {
        $(id)?.addEventListener('input', calcDpm);
    }
    fireSec.append(dpmRow);
    calcDpm();

    // 3. Stabilization
    const stabSec = group(panel, 'stabilization');
    for (const [k,[base,unit]] of Object.entries({
        moveDispersion:[c.moveDispersion ?? 0.2,''],
        turretDispersion:[g.turretDispersion ?? 0.1,''],
    })) numeric(stabSec,k,base,tr(unit),'stat',recipe.stats[k] ?? base);

    // 4. Mobility
    const mobSec = group(panel, 'mobility');
    for (const [k,[base,unit]] of Object.entries({
        maxSpeedFwd:[h.maxSpeedFwd,'kmh'], maxSpeedRev:[h.maxSpeedRev,'kmh'],
        hullSpeed:[c.hullSpeed,'dps'], turretSpeed:[fixed()?h.turretSpeed:t.turretSpeed,'dps'],
        enginePower:[h.enginePower,'ps'], mass:[h.mass ?? 40,'t'], terrainScale:[1,'x'],
    })) numeric(mobSec,k,base,tr(unit),'stat',recipe.stats[k] ?? base);
    const pwrRow = el('output','calibrated');
    const pwrVal = el('b');
    pwrRow.append(tr('pwrLabel'), pwrVal);
    const calcPwr = () => {
        const hp = +($('field-enginePower')?.value || h.enginePower);
        const m = +($('field-mass')?.value || h.mass || 40);
        pwrVal.textContent = m > 0 ? (hp / m).toFixed(1) + ' ' + tr('pwrUnit') : '—';
    };
    for (const id of ['field-enginePower','field-mass']) $(id)?.addEventListener('input', calcPwr);
    mobSec.append(pwrRow);
    calcPwr();
}
function stringFields() {
    const panel = $('strings');
    panel.replaceChildren();
    for (const [locale,suffix] of [['Русский',''],['English','En']]) {
        panel.append(el('h3','',locale));
        for (const prop of ['title','description']) {
            const key = prop+suffix, short = prop === 'title';
            const label = el('label','stack'), field = el(short?'input':'textarea');
            Object.assign(field,{id:'name-'+key,value:recipe[key],maxLength:short?48:320,required:short});
            field.oninput = () => {
                if (!focusStart) focusStart = clone(recipe);
                recipe[key] = field.value.replace(/[\n\r\t]/g,' ');
                field.setCustomValidity(short && !recipe[key].trim() ? tr('invalid') : '');
                metadata();
            };
            field.onblur = () => {
                if (focusStart && JSON.stringify(recipe) !== JSON.stringify(focusStart)) remember(focusStart);
                focusStart = null;
            };
            label.append(el('span','',tr(short?'name':'description')),field);
            panel.append(label);
        }
    }
}
function renderPanel() {
    modules();
    metadata();
    poseFields();
    statsFields();
    stringFields();
    $('undo').disabled = !history.length;
    gizmo?.draw();
}

function syncPoseInputs() {
    const spec = current();
    if (!spec) return;
    for (const key of transformKeys) {
        const box = $('field-' + key);
        if (!box) continue;
        const val = spec[key];
        box.value = val;
        const initial = key === 'scale' ? 1 : 0;
        box.classList.toggle('changed', val !== initial);
        const range = box.parentElement?.querySelector('input[type=range]');
        if (range) range.value = val;
    }
}

class GizmoController {
    constructor(canvas) {
        this.canvas = canvas;
        this.ctx = canvas.getContext('2d');
        this.mode = 'move';
        this.snap = false;
        this.hover = null;
        this.active = null;
        this.pointer = {x: 0, y: 0, inside: false};
        this.colors = {x: '#ff7b73', y: '#7be078', z: '#75b7ff', free: '#d4c4ff'};
        this.syncButtons();
    }

    syncButtons() {
        for (const btn of all('[data-gizmo]')) {
            const on = btn.dataset.gizmo === this.mode;
            btn.classList.toggle('active', on);
            btn.setAttribute('aria-pressed', String(on));
        }
        $('snapToggle')?.classList.toggle('active', this.snap);
    }

    setMode(mode) {
        if (this.mode === 'none' && mode !== 'none') viewer?.resetPreview(true);
        this.mode = mode;
        this.hover = null;
        this.syncButtons();
        this.draw();
    }

    effectiveMode() {
        if (!recipe || !viewer?.partFrames || !viewer?.lastCamera) return 'none';
        if (this.mode === 'none') return 'none';
        if (selected === 0) return 'scale';
        return this.mode;
    }

    basis() {
        const m = viewer?.partFrames?.[selected];
        const pm = viewer?.parentFrames?.[selected];
        if (!m || !pm) return null;
        const origin = [m[12], m[13], m[14]];
        const col = (mat, c) => [mat[c*4], mat[c*4+1], mat[c*4+2]];
        const norm = v => { const l = Math.hypot(...v) || 1; return [v[0]/l, v[1]/l, v[2]/l]; };
        const pScale = Math.hypot(pm[0], pm[1], pm[2]) || 1;
        const px = norm(col(pm, 0)), py = norm(col(pm, 1)), pz = norm(col(pm, 2));
        const lx = norm(col(m, 0)), ly = norm(col(m, 1)), lz = norm(col(m, 2));
        // Pitch axis is X rotated by yaw in parent space; roll axis is Z of local frame.
        const yRad = (current()?.yaw || 0) * Math.PI / 180;
        const cy = Math.cos(yRad), sy = Math.sin(yRad);
        const pitchAxis = [px[0]*cy - pz[0]*sy, px[1]*cy - pz[1]*sy, px[2]*cy - pz[2]*sy];
        return {origin, pScale, parent: {x: px, y: py, z: pz}, local: {x: lx, y: ly, z: lz},
                rot: {y: py, x: norm(pitchAxis), z: lz}};
    }

    worldRadius(origin) {
        const cam = viewer?.lastCamera;
        if (!cam) return 1;
        const d = cam.ortho ? cam.height * 1.94 : Math.max(.4,
            (origin[0]-cam.eye[0])*(-cam.back[0]) + (origin[1]-cam.eye[1])*(-cam.back[1]) + (origin[2]-cam.eye[2])*(-cam.back[2]));
        const worldPerPx = (cam.ortho ? cam.height : d / 1.94) / Math.max(1, cam.h);
        return worldPerPx * 82;
    }

    distToSeg(px, py, ax, ay, bx, by) {
        const dx = bx - ax, dy = by - ay, len2 = dx*dx + dy*dy || 1;
        const t = Math.max(0, Math.min(1, ((px-ax)*dx + (py-ay)*dy) / len2));
        return Math.hypot(px - (ax + t*dx), py - (ay + t*dy));
    }

    ringPoints(origin, axis, radius, segments = 48) {
        const ref = Math.abs(axis[1]) < .9 ? [0,1,0] : [1,0,0];
        const u = [axis[1]*ref[2]-axis[2]*ref[1], axis[2]*ref[0]-axis[0]*ref[2], axis[0]*ref[1]-axis[1]*ref[0]];
        const ul = Math.hypot(...u) || 1;
        u[0]/=ul; u[1]/=ul; u[2]/=ul;
        const v = [axis[1]*u[2]-axis[2]*u[1], axis[2]*u[0]-axis[0]*u[2], axis[0]*u[1]-axis[1]*u[0]];
        const pts = [];
        for (let i = 0; i <= segments; ++i) {
            const a = (i / segments) * Math.PI * 2;
            const ca = Math.cos(a) * radius, sa = Math.sin(a) * radius;
            const wp = [origin[0] + u[0]*ca + v[0]*sa, origin[1] + u[1]*ca + v[1]*sa, origin[2] + u[2]*ca + v[2]*sa];
            const sp = viewer.project(wp);
            pts.push(sp);
        }
        return pts;
    }

    planeQuad(origin, a1, a2, r) {
        const s0 = r * .24, s1 = r * .46;
        const pt = (u, v) => viewer.project([
            origin[0] + a1[0]*u + a2[0]*v,
            origin[1] + a1[1]*u + a2[1]*v,
            origin[2] + a1[2]*u + a2[2]*v,
        ]);
        const pts = [pt(s0, s0), pt(s1, s0), pt(s1, s1), pt(s0, s1)];
        return pts.every(Boolean) ? pts : null;
    }

    pointInQuad(x, y, q) {
        let pos = 0, neg = 0;
        for (let i = 0; i < 4; ++i) {
            const a = q[i], b = q[(i+1)%4];
            const c = (b[0]-a[0])*(y-a[1]) - (b[1]-a[1])*(x-a[0]);
            if (c > 0) pos++; else if (c < 0) neg++;
        }
        return pos === 0 || neg === 0;
    }

    hitTest(clientX, clientY) {
        const mode = this.effectiveMode();
        if (mode === 'none') return null;
        const b = this.basis();
        if (!b) return null;
        const o2 = viewer.project(b.origin);
        if (!o2) return null;
        const rect = this.canvas.getBoundingClientRect();
        const x = clientX - rect.left, y = clientY - rect.top;
        const r = this.worldRadius(b.origin);
        if (mode === 'move' || mode === 'scale') {
            if (Math.hypot(x - o2[0], y - o2[1]) <= 14) return {mode, axis: 'free'};
            const axes = mode === 'move' ? b.parent : b.local;
            let best = null, bestD = 12;
            for (const ax of ['x','y','z']) {
                const a = axes[ax];
                const tip = viewer.project([b.origin[0]+a[0]*r, b.origin[1]+a[1]*r, b.origin[2]+a[2]*r]);
                if (!tip) continue;
                const d = this.distToSeg(x, y, o2[0], o2[1], tip[0], tip[1]);
                if (d < bestD) { bestD = d; best = {mode, axis: ax}; }
            }
            if (best) return best;
            if (mode === 'move') {
                for (const [pl, a1, a2] of [['yz','y','z'], ['xz','x','z'], ['xy','x','y']]) {
                    const q = this.planeQuad(b.origin, axes[a1], axes[a2], r);
                    if (q && this.pointInQuad(x, y, q)) return {mode: 'move', axis: pl};
                }
            }
            if (mode === 'scale') {
                const d = Math.abs(Math.hypot(x - o2[0], y - o2[1]) - 94);
                if (d < 10) return {mode: 'scale', axis: 'free'};
            }
            return null;
        }
        if (mode === 'rotate') {
            let best = null, bestD = 10;
            for (const ax of ['y','x','z']) {
                const pts = this.ringPoints(b.origin, b.rot[ax], r * .92, 48);
                for (let i = 0; i < pts.length - 1; ++i) {
                    if (!pts[i] || !pts[i+1]) continue;
                    const d = this.distToSeg(x, y, pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1]);
                    if (d < bestD) { bestD = d; best = {mode: 'rotate', axis: ax}; }
                }
            }
            return best;
        }
        return null;
    }

    rayPlane(clientX, clientY, planeOrigin, planeNormal) {
        const r = viewer.ray(clientX, clientY);
        if (!r) return null;
        const denom = r.dir[0]*planeNormal[0] + r.dir[1]*planeNormal[1] + r.dir[2]*planeNormal[2];
        if (Math.abs(denom) < 1e-5) return null;
        const diff = [planeOrigin[0]-r.origin[0], planeOrigin[1]-r.origin[1], planeOrigin[2]-r.origin[2]];
        const t = (diff[0]*planeNormal[0] + diff[1]*planeNormal[1] + diff[2]*planeNormal[2]) / denom;
        if (t < 0 && !viewer.lastCamera.ortho) return null;
        return [r.origin[0]+r.dir[0]*t, r.origin[1]+r.dir[1]*t, r.origin[2]+r.dir[2]*t];
    }

    axisCoord(clientX, clientY, origin, axis) {
        const cam = viewer.lastCamera;
        if (!cam) return null;
        // Plane containing axis and facing camera as closely as possible.
        const c1 = [axis[1]*cam.back[2]-axis[2]*cam.back[1], axis[2]*cam.back[0]-axis[0]*cam.back[2], axis[0]*cam.back[1]-axis[1]*cam.back[0]];
        const n = [axis[1]*c1[2]-axis[2]*c1[1], axis[2]*c1[0]-axis[0]*c1[2], axis[0]*c1[1]-axis[1]*c1[0]];
        const nl = Math.hypot(...n);
        const normal = nl > 1e-4 ? [n[0]/nl, n[1]/nl, n[2]/nl] : cam.back;
        const hit = this.rayPlane(clientX, clientY, origin, normal);
        if (!hit) return null;
        return (hit[0]-origin[0])*axis[0] + (hit[1]-origin[1])*axis[1] + (hit[2]-origin[2])*axis[2];
    }

    beginTransform(mode, axis, clientX, clientY, modal = false, pointerId = null) {
        const b = this.basis();
        if (!b || !current()) return false;
        if (selected === 0 && mode !== 'scale') return false;
        const spec = current();
        const o2 = viewer.project(b.origin);
        if (!o2) return false;
        const rect = this.canvas.getBoundingClientRect();
        const sx = clientX - rect.left, sy = clientY - rect.top;
        const cam = viewer.lastCamera;
        const startDoc = clone(recipe);
        const startSpec = {dx: spec.dx, dy: spec.dy, dz: spec.dz, yaw: spec.yaw, pitch: spec.pitch, roll: spec.roll, scale: spec.scale};
        const state = {
            mode, axis, modal, pointerId, basis: b, origin2: o2,
            startDoc, startSpec, startClientX: clientX, startClientY: clientY,
            startAngle: Math.atan2(sy - o2[1], sx - o2[0]),
            startDist: Math.max(12, Math.hypot(sx - o2[0], sy - o2[1])),
            startHit: this.rayPlane(clientX, clientY, b.origin, cam.back),
            startPlaneHit: {}, startAxisT: {}, typed: '', readout: '',
        };
        for (const ax of ['x','y','z']) state.startAxisT[ax] = this.axisCoord(clientX, clientY, b.origin, b.parent[ax]);
        for (const [pl, nAx] of [['yz','x'], ['xz','y'], ['xy','z']]) {
            state.startPlaneHit[pl] = this.rayPlane(clientX, clientY, b.origin, b.parent[nAx]);
        }
        this.active = state;
        $('view').classList.add('gizmo-drag');
        if (pointerId !== null) $('view').setPointerCapture(pointerId);
        this.draw();
        return true;
    }

    applyTyped() {
        const a = this.active;
        if (!a) return;
        const spec = current();
        if (!spec) return;
        Object.assign(spec, a.startSpec);
        const bounds = session.transforms;
        const clampKey = (k, v) => Math.max(bounds[k][0], Math.min(bounds[k][1], v));
        const raw = a.typed.replace(',', '.');
        const num = Number(raw);
        const validNum = raw !== '' && raw !== '-' && raw !== '.' && raw !== '-.' && Number.isFinite(num);
        if (a.mode === 'move') {
            const ax = ['x','y','z'].includes(a.axis) ? a.axis : 'x';
            if (validNum) spec['d'+ax] = Number(clampKey('d'+ax, a.startSpec['d'+ax] + num).toFixed(3));
            a.readout = `${ax.toUpperCase()}: ${a.typed || '0'} ${tr('m')}`;
        } else if (a.mode === 'rotate') {
            const ax = ['x','y','z'].includes(a.axis) ? a.axis : 'y';
            const prop = ax === 'y' ? 'yaw' : ax === 'x' ? 'pitch' : 'roll';
            if (validNum) spec[prop] = Number(clampKey(prop, a.startSpec[prop] + num).toFixed(1));
            a.readout = `${tr(prop)}: ${a.typed || '0'}°`;
        } else if (a.mode === 'scale') {
            if (validNum && num > 0) spec.scale = Number(clampKey('scale', a.startSpec.scale * num).toFixed(2));
            a.readout = `${tr('scale')}: ${a.typed || '1'}×`;
        }
        viewer.place(recipe);
        metadata();
        syncPoseInputs();
        this.draw();
    }

    typeKey(key) {
        const a = this.active;
        if (!a) return false;
        if (key === 'Backspace') {
            a.typed = a.typed.slice(0, -1);
            if (a.typed) this.applyTyped();
            else this.updateTransform(this.pointer.x, this.pointer.y, null);
            return true;
        }
        if (key === '-') {
            a.typed = a.typed.startsWith('-') ? a.typed.slice(1) : '-' + a.typed;
            this.applyTyped();
            return true;
        }
        if ((key >= '0' && key <= '9') || key === '.' || key === ',') {
            if ((key === '.' || key === ',') && a.typed.includes('.')) return true;
            a.typed += key === ',' ? '.' : key;
            this.applyTyped();
            return true;
        }
        return false;
    }

    updateTransform(clientX, clientY, e) {
        const a = this.active;
        if (!a || a.typed) return;
        const spec = current();
        if (!spec) return;
        const fine = e?.shiftKey ? .2 : 1;
        const snapping = this.snap !== Boolean(e?.ctrlKey);
        const bounds = session.transforms;
        const clampKey = (k, v) => Math.max(bounds[k][0], Math.min(bounds[k][1], v));
        const round = (v, step) => Math.round(v / step) * step;
        const clean = v => Number(v.toFixed(3));

        if (a.mode === 'move') {
            if (a.axis === 'free') {
                const hit = this.rayPlane(clientX, clientY, a.basis.origin, viewer.lastCamera.back);
                if (!hit || !a.startHit) return;
                const d = [(hit[0]-a.startHit[0])*fine, (hit[1]-a.startHit[1])*fine, (hit[2]-a.startHit[2])*fine];
                for (const ax of ['x','y','z']) {
                    const u = a.basis.parent[ax];
                    const delta = (d[0]*u[0] + d[1]*u[1] + d[2]*u[2]) / a.basis.pScale;
                    let val = a.startSpec['d'+ax] + delta;
                    if (snapping) val = round(val, .1);
                    spec['d'+ax] = clean(clampKey('d'+ax, val));
                }
                a.readout = `X ${spec.dx.toFixed(2)}  Y ${spec.dy.toFixed(2)}  Z ${spec.dz.toFixed(2)} ${tr('m')}`;
            } else if (a.axis.length === 2) {
                const nAx = a.axis === 'yz' ? 'x' : a.axis === 'xz' ? 'y' : 'z';
                const hit = this.rayPlane(clientX, clientY, a.basis.origin, a.basis.parent[nAx]);
                const h0 = a.startPlaneHit[a.axis];
                if (!hit || !h0) return;
                const d = [(hit[0]-h0[0])*fine, (hit[1]-h0[1])*fine, (hit[2]-h0[2])*fine];
                const [a1, a2] = [a.axis[0], a.axis[1]];
                for (const ax of [a1, a2]) {
                    const u = a.basis.parent[ax];
                    const delta = (d[0]*u[0] + d[1]*u[1] + d[2]*u[2]) / a.basis.pScale;
                    let val = a.startSpec['d'+ax] + delta;
                    if (snapping) val = round(val, .1);
                    spec['d'+ax] = clean(clampKey('d'+ax, val));
                }
                a.readout = `${a1.toUpperCase()} ${spec['d'+a1].toFixed(2)}  ${a2.toUpperCase()} ${spec['d'+a2].toFixed(2)} ${tr('m')}`;
            } else {
                const t = this.axisCoord(clientX, clientY, a.basis.origin, a.basis.parent[a.axis]);
                const t0 = a.startAxisT[a.axis];
                if (t === null || t0 === null) return;
                const key = 'd' + a.axis;
                let val = a.startSpec[key] + ((t - t0) / a.basis.pScale) * fine;
                if (snapping) val = round(val, .1);
                spec[key] = clean(clampKey(key, val));
                const delta = spec[key] - a.startSpec[key];
                a.readout = `${a.axis.toUpperCase()} ${(delta >= 0 ? '+' : '')}${delta.toFixed(2)} ${tr('m')} (${spec[key].toFixed(2)})`;
            }
        } else if (a.mode === 'rotate') {
            const rect = this.canvas.getBoundingClientRect();
            const sx = clientX - rect.left, sy = clientY - rect.top;
            const cur = Math.atan2(sy - a.origin2[1], sx - a.origin2[0]);
            let dRad = cur - a.startAngle;
            if (dRad > Math.PI) dRad -= Math.PI * 2;
            if (dRad < -Math.PI) dRad += Math.PI * 2;
            const ax = a.axis === 'free' ? 'y' : a.axis;
            const rotAxis = a.basis.rot[ax];
            const cam = viewer.lastCamera;
            const facing = rotAxis[0]*cam.back[0] + rotAxis[1]*cam.back[1] + rotAxis[2]*cam.back[2];
            const sign = facing >= 0 ? -1 : 1;
            const prop = ax === 'y' ? 'yaw' : ax === 'x' ? 'pitch' : 'roll';
            let deg = a.startSpec[prop] + (dRad * 180 / Math.PI) * sign * fine;
            if (snapping) deg = round(deg, 5);
            deg = Number(clampKey(prop, deg).toFixed(1));
            spec[prop] = deg;
            const dDeg = deg - a.startSpec[prop];
            a.readout = `${tr(prop)} ${(dDeg >= 0 ? '+' : '')}${dDeg.toFixed(1)}° (${deg.toFixed(1)}°)`;
        } else if (a.mode === 'scale') {
            const rect = this.canvas.getBoundingClientRect();
            const sx = clientX - rect.left, sy = clientY - rect.top;
            const dist = Math.max(4, Math.hypot(sx - a.origin2[0], sy - a.origin2[1]));
            const ratio = 1 + ((dist / a.startDist) - 1) * fine;
            let val = a.startSpec.scale * ratio;
            if (snapping) val = round(val, .05);
            spec.scale = Number(clampKey('scale', val).toFixed(2));
            a.readout = `${tr('scale')} ${spec.scale.toFixed(2)}×`;
        }
        viewer.place(recipe);
        metadata();
        syncPoseInputs();
        this.draw();
    }

    endTransform(cancel = false) {
        const a = this.active;
        if (!a) return;
        this.active = null;
        $('view').classList.remove('gizmo-drag');
        if (a.pointerId !== null) {
            try { $('view').releasePointerCapture(a.pointerId); } catch {}
        }
        if (cancel) {
            Object.assign(current(), a.startSpec);
            viewer.place(recipe);
            metadata();
            syncPoseInputs();
        } else if (JSON.stringify(a.startDoc) !== JSON.stringify(recipe)) {
            remember(a.startDoc);
            poseChanged();
        }
        this.draw();
    }

    setAxisLock(ax, plane = false) {
        const a = this.active;
        if (!a || !a.modal) return;
        const spec = current();
        Object.assign(spec, a.startSpec);
        const target = plane && a.mode === 'move' ? (ax === 'x' ? 'yz' : ax === 'y' ? 'xz' : 'xy') : ax;
        a.axis = a.axis === target ? 'free' : target;
        if (a.typed) this.applyTyped();
        else this.updateTransform(this.pointer.x, this.pointer.y, null);
    }

    draw() {
        const c = this.canvas, ctx = this.ctx;
        if (!c || !ctx || !viewer?.lastCamera) return;
        const w = c.clientWidth, h = c.clientHeight;
        if (!w || !h) return;
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        if (c.width !== Math.round(w*dpr) || c.height !== Math.round(h*dpr)) {
            c.width = Math.round(w*dpr);
            c.height = Math.round(h*dpr);
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);

        const mode = this.active ? this.active.mode : this.effectiveMode();
        if (mode === 'none') return;
        const b = this.active ? this.active.basis : this.basis();
        if (!b) return;
        const o2 = viewer.project(b.origin);
        if (!o2) return;
        const r = this.worldRadius(b.origin);
        const hiAxis = this.active ? this.active.axis : this.hover?.axis;

        // Infinite guide line when locked to an axis during drag / modal transform
        if (this.active && ['x','y','z'].includes(this.active.axis) && mode !== 'rotate') {
            const ax = this.active.axis;
            const dir = mode === 'move' ? b.parent[ax] : b.local[ax];
            const p1 = viewer.project([b.origin[0]-dir[0]*r*40, b.origin[1]-dir[1]*r*40, b.origin[2]-dir[2]*r*40]);
            const p2 = viewer.project([b.origin[0]+dir[0]*r*40, b.origin[1]+dir[1]*r*40, b.origin[2]+dir[2]*r*40]);
            if (p1 && p2) {
                ctx.save();
                ctx.strokeStyle = this.colors[ax];
                ctx.globalAlpha = .45;
                ctx.lineWidth = 1.25;
                ctx.setLineDash([6, 5]);
                ctx.beginPath();
                ctx.moveTo(p1[0], p1[1]);
                ctx.lineTo(p2[0], p2[1]);
                ctx.stroke();
                ctx.restore();
            }
        }

        if (mode === 'move' || mode === 'scale') {
            const axes = mode === 'move' ? b.parent : b.local;
            // Plane handles for Move gizmo (like Blender XY / XZ / YZ squares)
            if (mode === 'move') {
                for (const [pl, a1, a2, colKey] of [['yz','y','z','x'], ['xz','x','z','y'], ['xy','x','y','z']]) {
                    const q = this.planeQuad(b.origin, axes[a1], axes[a2], r);
                    if (!q) continue;
                    const hot = hiAxis === pl;
                    ctx.save();
                    ctx.beginPath();
                    ctx.moveTo(q[0][0], q[0][1]);
                    for (let i = 1; i < 4; ++i) ctx.lineTo(q[i][0], q[i][1]);
                    ctx.closePath();
                    ctx.fillStyle = hot ? '#ffffff' : this.colors[colKey];
                    ctx.globalAlpha = hot ? .42 : .18;
                    ctx.fill();
                    ctx.globalAlpha = hot ? .95 : .55;
                    ctx.strokeStyle = hot ? '#ffffff' : this.colors[colKey];
                    ctx.lineWidth = hot ? 1.8 : 1.1;
                    ctx.stroke();
                    ctx.restore();
                }
            }
            // Draw back-to-front by tip depth
            const items = ['x','y','z'].map(ax => {
                const a = axes[ax];
                const tip = viewer.project([b.origin[0]+a[0]*r, b.origin[1]+a[1]*r, b.origin[2]+a[2]*r]);
                return {ax, tip, z: tip ? tip[2] : 1};
            }).sort((a, b) => b.z - a.z);

            if (mode === 'scale') {
                ctx.save();
                ctx.strokeStyle = hiAxis === 'free' ? '#ffffff' : 'rgba(212,196,255,.45)';
                ctx.lineWidth = hiAxis === 'free' ? 2.2 : 1.4;
                ctx.setLineDash([5, 4]);
                ctx.beginPath();
                ctx.arc(o2[0], o2[1], 94, 0, Math.PI * 2);
                ctx.stroke();
                ctx.restore();
            }

            for (const {ax, tip} of items) {
                if (!tip) continue;
                const hot = hiAxis === ax;
                const col = hot ? '#ffffff' : this.colors[ax];
                const dx = tip[0] - o2[0], dy = tip[1] - o2[1];
                const len = Math.hypot(dx, dy);
                if (len < 3) continue;
                const ux = dx / len, uy = dy / len;

                ctx.save();
                ctx.strokeStyle = col;
                ctx.fillStyle = col;
                ctx.lineWidth = hot ? 3.2 : 2.2;
                ctx.lineCap = 'round';
                ctx.shadowColor = 'rgba(0,0,0,.65)';
                ctx.shadowBlur = 4;
                ctx.beginPath();
                ctx.moveTo(o2[0] + ux*10, o2[1] + uy*10);
                ctx.lineTo(tip[0], tip[1]);
                ctx.stroke();

                if (mode === 'move') {
                    const ah = 10, aw = 4.6;
                    ctx.beginPath();
                    ctx.moveTo(tip[0] + ux*4, tip[1] + uy*4);
                    ctx.lineTo(tip[0] - ux*ah - uy*aw, tip[1] - uy*ah + ux*aw);
                    ctx.lineTo(tip[0] - ux*ah + uy*aw, tip[1] - uy*ah - ux*aw);
                    ctx.closePath();
                    ctx.fill();
                } else {
                    ctx.translate(tip[0], tip[1]);
                    ctx.rotate(Math.atan2(uy, ux));
                    ctx.fillRect(-5, -5, 10, 10);
                }
                ctx.restore();

                // Axis label pill
                ctx.save();
                ctx.font = '700 10.5px Inter, system-ui, sans-serif';
                ctx.fillStyle = col;
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.shadowColor = 'rgba(0,0,0,.85)';
                ctx.shadowBlur = 4;
                ctx.fillText(ax.toUpperCase(), tip[0] + ux*15, tip[1] + uy*15);
                ctx.restore();
            }

            // Center free-drag handle
            ctx.save();
            ctx.beginPath();
            ctx.arc(o2[0], o2[1], hiAxis === 'free' ? 8 : 6.5, 0, Math.PI * 2);
            ctx.fillStyle = hiAxis === 'free' ? '#d4c4ff' : 'rgba(15,15,22,.85)';
            ctx.strokeStyle = hiAxis === 'free' ? '#ffffff' : '#d4c4ff';
            ctx.lineWidth = 2;
            ctx.fill();
            ctx.stroke();
            ctx.restore();
        } else if (mode === 'rotate') {
            for (const ax of ['y','x','z']) {
                const hot = hiAxis === ax;
                const col = hot ? '#ffffff' : this.colors[ax];
                const pts = this.ringPoints(b.origin, b.rot[ax], r * .92, 48);
                ctx.save();
                ctx.strokeStyle = col;
                ctx.lineCap = 'round';
                for (let i = 0; i < pts.length - 1; ++i) {
                    const p = pts[i], q = pts[i+1];
                    if (!p || !q) continue;
                    const front = (p[2] + q[2]) * .5 <= o2[2] + .0002;
                    ctx.globalAlpha = hot ? (front ? 1 : .45) : (front ? .9 : .24);
                    ctx.lineWidth = hot ? (front ? 3.2 : 1.8) : (front ? 2.2 : 1.2);
                    ctx.beginPath();
                    ctx.moveTo(p[0], p[1]);
                    ctx.lineTo(q[0], q[1]);
                    ctx.stroke();
                }
                ctx.restore();
            }
            ctx.save();
            ctx.beginPath();
            ctx.arc(o2[0], o2[1], 4, 0, Math.PI * 2);
            ctx.fillStyle = '#d4c4ff';
            ctx.fill();
            ctx.restore();
        }

        // Live numeric readout pill during active transform
        if (this.active?.readout) {
            const text = this.active.readout;
            ctx.save();
            ctx.font = '600 12px Inter, system-ui, sans-serif';
            const tw = ctx.measureText(text).width;
            const bx = Math.max(12, Math.min(w - tw - 28, o2[0] - tw/2 - 10));
            const by = Math.max(12, o2[1] - 118);
            ctx.fillStyle = 'rgba(12,12,18,.9)';
            ctx.strokeStyle = 'rgba(212,196,255,.5)';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.roundRect(bx, by, tw + 20, 26, 7);
            ctx.fill();
            ctx.stroke();
            ctx.fillStyle = '#f3f2f7';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(text, bx + 10, by + 13);
            ctx.restore();
        }
    }
}

function capture(manual) {
    clearTimeout(timer);
    proof = null;
    $('auto').classList.toggle('active',!manual);
    $('snapshot').classList.toggle('active',manual);
    const fallback = $('fallback').checked || !viewer;
    $('auto').disabled = $('snapshot').disabled = fallback;
    if (fallback) {
        $('icon').src = portrait(recipe.hull.tank);
        $('icon').hidden = false;
        $('hud').hidden = true;
        return;
    }
    try {
        proof = viewer.capture(manual);
        $('icon').src = proof.icon;
        $('hud').src = proof.hudIcon;
        $('icon').hidden = $('hud').hidden = false;
    } catch {
        $('icon').hidden = $('hud').hidden = true;
        notify(tr('captureFailed'),true);
    }
}
function blank(tank) {
    return {tank,variant:0,dx:0,dy:0,dz:0,yaw:0,pitch:0,roll:0,scale:1};
}
function base(tank) {
    const row = index.get(tank);
    return {version:1,title:row.names.ru,titleEn:row.names.en,description:'',descriptionEn:'',
            chassis:blank(tank),hull:blank(tank),turret:{...blank(tank),none:false},gun:blank(tank),
            stats:{},extras:[]};
}
function defaultTank() {
    const preset = ['ussr/IS-7','ussr/IS-4','germany/E-100'];
    if (!preset.every(k => index.has(k))) return base(tanks[0].id);
    const doc = base(preset[0]);
    doc.title = 'Гранит';
    doc.titleEn = 'Granit';
    doc.turret.tank = preset[1];
    doc.gun.tank = preset[2];
    return doc;
}

async function mesh(spec,role) {
    const q = new URLSearchParams({tank:spec.tank,part:role,variant:spec.variant}).toString();
    if (meshCache.has(q)) return meshCache.get(q);
    const item = await get('mesh?'+q);
    meshCache.set(q,item);
    if (meshCache.size > 18) meshCache.delete(meshCache.keys().next().value);
    return item;
}

async function load(doc,pick = selected,save = true, anim = false) {
    if (busy) return false;
    clearTimeout(timer);
    setBusy('reading');
    const before = recipe;
    try {
        if (doc.turret.none) Object.assign(doc.turret,{tank:doc.hull.tank,variant:0});
        const list = [...roles.map(k=>doc[k]),...doc.extras];
        const data = await Promise.all(list.map((p,i) => mesh(p,roles[i] || p.part)));
        if (!doc.turret.none && !data[2].hasTurret) {
            Object.assign(doc.turret,{none:true,tank:doc.hull.tank,variant:0});
            data[2] = await mesh(doc.turret,'turret');
            notify(tr('autoFixed'));
        }
        if (doc.turret.none) {
            for (const extra of doc.extras) if (extra.parent === 'turret') extra.parent = 'hull';
        }
        if (doc.extras.some((p,i) => p.part === 'turret' && !data[4+i].hasTurret)) throw Error(tr('autoFixed'));
        if (viewer) {
            const warnings = await viewer.load(doc,data);
            if (warnings) notify(tr('textureWarning'),true);
            if (anim) viewer.triggerAssemblyAnim(anim === 'spin');
        }
        if (save && before) remember(before);
        recipe = doc;
        meshes = data;
        selected = pick;
        renderPanel();
        if (doc.turret.none && !data[3].gunArmor) notify(tr('noGunArmor'),true);
        capture(false);
        return true;
    } catch (e) {
        failure(e);
        if (recipe) renderPanel();
        return false;
    } finally {
        setBusy(false);
    }
}

function openPicker(target) {
    choice = target;
    $('pickerTitle').textContent = target === 'base' ? tr('whole') :
        target === 'add' ? tr('add') : tr('donor')+' · '+label(target);
    $('extraType').hidden = target !== 'add';
    if (target === 'add') options($('extraType'),roles.map(k=>[k,tr('extraKind')+' · '+tr(k)]),'gun');
    $('picker').showModal();
    search();
    $('search').focus();
    $('search').select();
}
function search() {
    const q = $('search').value.toLowerCase().trim();
    const found = tanks.filter(t =>
        (!$('nation').value || $('nation').value === t.nation) &&
        (!$('kind').value || $('kind').value === t.class) &&
        (!$('tier').value || +$('tier').value === t.tier) &&
        (!q || [t.id,t.names.ru,t.names.en].join(' ').toLowerCase().includes(q)));
    $('found').textContent = found.length ? tr('found')+' · '+found.length : tr('empty');
    const list = $('catalog');
    list.scrollTop = 0;
    list.replaceChildren();
    let cursor = 0;
    function page() {
        for (const row of found.slice(cursor,cursor+36)) {
            const button = el('button','tank');
            button.dataset.key = row.id;
            title(button,nameOf(row.id)+' · '+row.id);
            button.append(el('small','',[tiers[row.tier],tr(row.nation),tr(row.class)].join(' · ')),
                          thumbnail(row.id,true),el('strong','',nameOf(row.id)));
            button.onclick = () => choose(row.id);
            list.append(button);
            ++cursor;
        }
    }
    list.onscroll = () => {
        if (cursor < found.length && list.scrollTop + list.clientHeight >= list.scrollHeight - 360) page();
    };
    page();
}
async function choose(tank) {
    const doc = clone(recipe);
    $('picker').close();
    showTab('pose');
    if (choice === 'base') {
        await load(base(tank),1,true,'drop');
    } else if (choice === 'add') {
        const part = $('extraType').value;
        const parent = roles[selected] || 'hull';
        doc.extras.push({...blank(tank),part,parent,scale:.5});
        await load(doc,doc.extras.length+3,true,'drop');
    } else {
        const spec = choice < 4 ? doc[roles[choice]] : doc.extras[choice-4];
        Object.assign(spec,{tank,variant:0});
        if (choice === 2) spec.none = false;
        await load(doc,choice,true,'drop');
    }
}
function replaceOne(field,value) {
    const doc = clone(recipe);
    const part = selected < 4 ? doc[roles[selected]] : doc.extras[selected-4];
    part[field] = value;
    return load(doc);
}
function download(blob, file) {
    const url = URL.createObjectURL(blob), anchor = el('a');
    anchor.download = file;
    anchor.href = url;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url),30000);
}
function valid() {
    const invalid = document.querySelector('#inspector :invalid');
    if (!invalid) return true;
    showTab(invalid.closest('#names') ? 'names' : invalid.closest('#stats') ? 'stats' : 'pose');
    invalid.reportValidity();
    notify(tr('invalid'),true);
    return false;
}
async function build(install) {
    if (!valid() || busy) return;
    if (fixed() && !meshes[3].gunArmor) return notify(tr('noGunArmor'),true);
    if (!$('fallback').checked && !proof) capture(false);
    if (!$('fallback').checked && !proof) return;
    try {
        setBusy('compiling');
        const response = await request('build',{recipe,install,...proof});
        if (install) {
            const data = await response.json();
            notify((data.installed ? tr('installed') : tr('stored'))+' · '+data.file+
                   (data.installed ? '. '+tr('restart') : ''));
        } else {
            const name = response.headers.get('Content-Disposition')?.match(/"([\w-]+\.sbpack)"/)?.[1];
            download(await response.blob(),name || 'workshop.sbpack');
        }
    } catch (e) {
        failure(e);
    } finally {
        setBusy(false);
    }
}
function bind() {
    $('lang').onclick = () => {
        lang = lang === 'ru' ? 'en' : 'ru';
        updateLabels();
        renderPanel();
    };
    $('hide').onclick = () => $('notice').hidden = true;
    $('new').onclick = () => openPicker('base');
    const oscillatingRe = /AMX_?(12|13|50(?!Fosh))|Bat[-_]Chat|Char_de_25t|Lorraine40t|Somua_SM|Kranvagn|EMIL_|Strv_74A2|T57_58|T54E1|\bT69\b|\bT71\b|A132_T77|M-[3567]-Y|ASTRON_REX|Projet_4_1/i;
    const isOscillating = t => t.class !== 'AT-SPG' && oscillatingRe.test(t.id);
    $('random').onclick = () => {
        if (busy || !tanks.length) return;
        const pick = list => list[Math.floor(Math.random() * list.length)];
        const turreted = tanks.filter(t => t.class !== 'AT-SPG' && t.class !== 'SPG');
        const tds = tanks.filter(t => t.class === 'AT-SPG');
        const nonOsc = tanks.filter(t => !isOscillating(t));
        const casemate = tds.length && Math.random() < .2;
        const c = pick(tanks);
        const h = pick(casemate ? tds : (turreted.length ? turreted : tanks));
        const doc = base(h.id);
        doc.chassis = blank(c.id);
        doc.hull = blank(h.id);
        const tag = (row, loc) => (row.names[loc] || row.id).split(/\s+/)[0].slice(0, 14);
        if (casemate) {
            const g = pick(nonOsc.length ? nonOsc : tanks);
            doc.turret = {...blank(h.id), none: true};
            doc.gun = blank(g.id);
            doc.title = `${tag(h, 'ru')} × ${tag(g, 'ru')}`.slice(0, 48);
            doc.titleEn = `${tag(h, 'en')} x ${tag(g, 'en')}`.slice(0, 48);
            load(doc, 3, true, 'spin');
        } else {
            const t = pick(turreted.length ? turreted : tanks);
            const g = isOscillating(t) ? t : pick(nonOsc.length ? nonOsc : tanks);
            doc.turret = {...blank(t.id), none: false};
            doc.gun = blank(g.id);
            doc.title = `${tag(h, 'ru')} × ${tag(t, 'ru')}`.slice(0, 48);
            doc.titleEn = `${tag(h, 'en')} x ${tag(t, 'en')}`.slice(0, 48);
            load(doc, 2, true, 'spin');
        }
    };
    $('replace').onclick = () => openPicker(selected);
    $('dismiss').onclick = () => $('picker').close();
    for (const id of ['nation','kind','tier','search']) $(id).oninput = search;
    $('clear').onclick = () => {
        for (const id of ['nation','kind','tier','search']) $(id).value = '';
        search();
    };
    $('picker').onclick = e => {
        const b = $('picker').getBoundingClientRect();
        if (e.target === $('picker') && (e.clientX<b.left || e.clientX>b.right || e.clientY<b.top || e.clientY>b.bottom))
            $('picker').close();
    };
    $('fixed').onchange = () => {
        const doc = clone(recipe);
        doc.turret.none = $('fixed').checked;
        load(doc,2);
        showTab('pose');
    };
    $('variant').onchange = () => replaceOne('variant',+$('variant').value);
    $('parent').onchange = () => replaceOne('parent',$('parent').value);
    $('add').onclick = () => openPicker('add');
    $('remove').onclick = () => {
        const doc = clone(recipe);
        doc.extras.splice(selected-4,1);
        load(doc,1);
    };
    for (const button of all('[data-tab]')) button.onclick = () => showTab(button.dataset.tab);
    for (const control of all('[data-view]')) {
        control.onclick = () => {
            viewer?.view(control.dataset.view);
            for (const other of all('[data-view]')) other.classList.toggle('active',other === control);
        };
    }
    $('view').addEventListener('pointermove', e => {
        if (e.buttons === 1) for (const btn of all('[data-view]')) btn.classList.toggle('active',btn.dataset.view === 'home');
    });
    $('fit').onclick = () => viewer?.fit(true);
    $('gridToggle').onclick = () => {
        if (viewer) {
            viewer.grid = $('gridToggle').classList.toggle('active');
            viewer.draw();
        }
    };
    $('reset').onclick = () => {
        remember();
        if (tab === 'pose') {
            for (const k of transformKeys) current()[k] = k === 'scale' ? 1 : 0;
            poseChanged();
        } else if (tab === 'stats') recipe.stats = {};
        renderPanel();
    };
    $('undo').onclick = async () => {
        if (!history.length || busy) return;
        const [doc,previous] = history.pop();
        if (!await load(doc,previous,false)) history.push([doc,previous]);
        $('undo').disabled = !history.length;
    };
    document.addEventListener('keydown', e => {
        if (busy || $('picker').open) return;
        const typing = e.target.matches('input,textarea,select');
        const c = e.code;
        if ((e.ctrlKey || e.metaKey) && c === 'KeyZ' && !typing) {
            e.preventDefault();
            $('undo').click();
            return;
        }
        if (typing) return;
        if (gizmo?.active) {
            if (e.key === 'Escape') { e.preventDefault(); gizmo.endTransform(true); return; }
            if (e.key === 'Enter' || c === 'NumpadEnter') { e.preventDefault(); gizmo.endTransform(false); return; }
            if (c === 'KeyX' || c === 'KeyY' || c === 'KeyZ') {
                e.preventDefault();
                gizmo.setAxisLock(c[3].toLowerCase(), e.shiftKey);
                return;
            }
            if (gizmo.typeKey(e.key)) { e.preventDefault(); return; }
            return;
        }
        if (e.altKey && (c === 'KeyG' || c === 'KeyR' || c === 'KeyS')) {
            e.preventDefault();
            const spec = current();
            if (!spec) return;
            remember();
            if (c === 'KeyG' && selected !== 0) { spec.dx = spec.dy = spec.dz = 0; }
            else if (c === 'KeyR' && selected !== 0) { spec.yaw = spec.pitch = spec.roll = 0; }
            else if (c === 'KeyS') { spec.scale = 1; }
            poseChanged();
            syncPoseInputs();
            gizmo?.draw();
            return;
        }
        const digit = c.startsWith('Digit') ? c[5] : c.startsWith('Numpad') && c.length === 7 ? c[6] : '';
        if ((e.ctrlKey || e.metaKey) && (digit === '1' || digit === '3' || digit === '7')) {
            e.preventDefault();
            const inv = {'1':'back','3':'left','7':'bottom'}[digit];
            viewer?.view(inv);
            for (const other of all('[data-view]')) other.classList.remove('active');
            return;
        }
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        if (c === 'KeyG' || c === 'KeyR' || c === 'KeyS') {
            e.preventDefault();
            const mode = c === 'KeyG' ? 'move' : c === 'KeyR' ? 'rotate' : 'scale';
            gizmo?.setMode(mode);
            if (gizmo?.pointer.inside && (selected !== 0 || mode === 'scale')) {
                gizmo.beginTransform(mode, mode === 'rotate' ? 'y' : 'free', gizmo.pointer.x, gizmo.pointer.y, true, null);
            }
        } else if (c === 'KeyV') {
            e.preventDefault();
            gizmo?.setMode(gizmo.mode === 'none' ? 'move' : 'none');
        } else if (c === 'KeyF' || e.key === 'Home') {
            e.preventDefault();
            viewer?.fit(true);
        } else if (e.key === '.' || c === 'Period' || c === 'NumpadDecimal') {
            e.preventDefault();
            viewer?.focusPart(selected);
        } else if (digit === '9') {
            e.preventDefault();
            viewer?.view('flip');
        } else if (digit === '1' || digit === '3' || digit === '7' || digit === '0') {
            e.preventDefault();
            const map = {'1':'front','3':'side','7':'top','0':'home'};
            const name = map[digit];
            viewer?.view(name);
            for (const other of all('[data-view]')) other.classList.toggle('active', other.dataset.view === name);
        } else if (digit === '5') {
            e.preventDefault();
            if (viewer) { viewer.ortho = !viewer.ortho; viewer.fit(); }
        }
    });
    for (const btn of all('[data-gizmo]')) btn.onclick = () => gizmo?.setMode(btn.dataset.gizmo);
    $('snapToggle').onclick = () => {
        if (!gizmo) return;
        gizmo.snap = !gizmo.snap;
        gizmo.syncButtons();
    };
    $('rename').onclick = () => {
        showTab('names');
        $('name-title'+(lang === 'en' ? 'En' : '')).select();
    };
    $('auto').onclick = () => capture(false);
    $('snapshot').onclick = () => capture(true);
    $('fallback').onchange = () => capture(false);
    $('install').onclick = () => build(true);
    $('download').onclick = () => build(false);
    $('save').onclick = async () => {
        if (!valid()) return;
        try {
            const data = await request('recipe',recipe);
            const name = recipe.title.replace(/[^\p{L}\d_-]+/gu,'-');
            download(await data.blob(),'solbreaker-'+name+'.json');
        } catch (e) {failure(e);}
    };
    $('open').onclick = () => $('file').click();
    $('file').onchange = async () => {
        const file = $('file').files[0];
        if (!file) return;
        $('file').value = '';
        try {
            if (file.size > 16384) throw Error(tr('limit'));
            const next = await get('recipe',await file.text());
            if (await load(next,1)) notify(tr('ready'));
        } catch (e) {failure(e);}
    };
}
async function start() {
    setBusy('opening');
    session = await get('session');
    lang = session.language;
    tanks = (await get('tanks')).tanks;
    if (!tanks.length) throw Error(tr('noVehicles'));
    index = new Map(tanks.map(t=>[t.id,t]));
    updateLabels();
    bind();
    try {
        viewer = new Viewer($('view'));
        gizmo = new GizmoController($('gizmo'));
        let puppet = null;
        viewer.onRender = () => gizmo.draw();
        viewer.onHover = e => {
            gizmo.pointer = {x: e.clientX, y: e.clientY, inside: true};
            if (puppet && puppet.id === e.pointerId) {
                const dx = e.clientX - puppet.x, dy = e.clientY - puppet.y;
                puppet.x = e.clientX;
                puppet.y = e.clientY;
                const p = viewer.preview;
                if (puppet.part === 0 || puppet.part === 1) {
                    const rock = Math.max(-2.5, Math.min(2.5, -dx * .12));
                    viewer.setPreview({
                        hullYaw: (p.hullYaw + dx * .45) % 360,
                        trackScroll: p.trackScroll - dx * .014,
                        pitchRock: rock,
                    });
                } else if (puppet.part === 2) {
                    const lim = fixed() ? Math.min(recipe.stats.yawLimit ?? meshes[1].stats.yawLimit ?? 10, 180)
                                        : (recipe.stats.yawLimit ?? meshes[2].stats.yawLimit ?? 180);
                    let ny = p.turretYaw + dx * .45;
                    if (lim < 180) ny = Math.max(-lim, Math.min(lim, ny));
                    viewer.setPreview({turretYaw: ny});
                } else if (puppet.part === 3) {
                    const lim = fixed() ? Math.min(recipe.stats.yawLimit ?? meshes[1].stats.yawLimit ?? 10, 180)
                                        : (recipe.stats.yawLimit ?? meshes[2].stats.yawLimit ?? 180);
                    const dep = recipe.stats.depression ?? meshes[3].stats.depression ?? 7;
                    const elev = recipe.stats.elevation ?? meshes[3].stats.elevation ?? 20;
                    let ny = p.turretYaw + dx * .45;
                    if (lim < 180) ny = Math.max(-lim, Math.min(lim, ny));
                    const np = Math.max(-dep, Math.min(elev, p.gunPitch - dy * .28));
                    viewer.setPreview({turretYaw: ny, gunPitch: np});
                }
                return;
            }
            if (gizmo.active) {
                gizmo.updateTransform(e.clientX, e.clientY, e);
                return;
            }
            const hit = gizmo.hitTest(e.clientX, e.clientY);
            const changed = hit?.axis !== gizmo.hover?.axis || hit?.mode !== gizmo.hover?.mode;
            gizmo.hover = hit;
            $('view').classList.toggle('gizmo-hover', Boolean(hit));
            if (changed) gizmo.draw();
        };
        viewer.onPointerDown = e => {
            gizmo.pointer = {x: e.clientX, y: e.clientY, inside: true};
            if (gizmo.active?.modal) {
                e.preventDefault();
                gizmo.endTransform(e.button !== 0);
                return true;
            }
            if (e.button !== 0 || e.shiftKey || e.altKey || e.ctrlKey) return false;
            if (gizmo.mode === 'none') {
                const part = viewer.pickPart(e.clientX, e.clientY);
                if (part >= 0 && part <= 3) {
                    e.preventDefault();
                    puppet = {id: e.pointerId, part, x: e.clientX, y: e.clientY};
                    $('view').setPointerCapture(e.pointerId);
                    $('view').classList.add('gizmo-drag');
                    return true;
                }
                return false;
            }
            const hit = gizmo.hitTest(e.clientX, e.clientY);
            if (!hit) return false;
            e.preventDefault();
            return gizmo.beginTransform(hit.mode, hit.axis, e.clientX, e.clientY, false, e.pointerId);
        };
        viewer.onClick = e => {
            if (gizmo.active || puppet) return;
            const part = viewer.pickPart(e.clientX, e.clientY);
            if (part >= 0 && part < specs().length && part !== selected) {
                selected = part;
                showTab('pose');
                renderPanel();
            }
        };
        viewer.onDblClick = () => {
            if (gizmo.mode === 'none') {
                viewer.resetPreview(true);
                return true;
            }
            return Boolean(gizmo.hitTest(gizmo.pointer.x, gizmo.pointer.y));
        };
        const viewEl = $('view');
        const endPuppet = e => {
            if (!puppet || (e && puppet.id !== e.pointerId)) return;
            const pid = puppet.id;
            puppet = null;
            viewEl.classList.remove('gizmo-drag');
            try { viewEl.releasePointerCapture(pid); } catch {}
            if (viewer.preview.pitchRock) viewer.setPreview({pitchRock: 0});
        };
        viewEl.addEventListener('pointerleave', () => {
            gizmo.pointer.inside = false;
            if (!gizmo.active && gizmo.hover) { gizmo.hover = null; viewEl.classList.remove('gizmo-hover'); gizmo.draw(); }
        });
        viewEl.addEventListener('pointerup', e => {
            endPuppet(e);
            if (gizmo.active && !gizmo.active.modal && gizmo.active.pointerId === e.pointerId) {
                gizmo.endTransform(false);
            }
        });
        viewEl.addEventListener('lostpointercapture', () => {
            endPuppet(null);
            if (gizmo.active && !gizmo.active.modal) gizmo.endTransform(false);
        });
        window.addEventListener('pointermove', e => {
            if (gizmo.active?.modal) {
                gizmo.pointer = {x: e.clientX, y: e.clientY, inside: true};
                gizmo.updateTransform(e.clientX, e.clientY, e);
            }
        });
        window.addEventListener('pointerdown', e => {
            if (gizmo.active?.modal && e.target !== viewEl) {
                gizmo.endTransform(e.button !== 0);
            }
        });
    } catch (error) {
        console.warn(error.message);
        $('fallback').checked = $('fallback').disabled = true;
        notify(tr('unavailable'),true);
    }
    setBusy(null);
    const loaded = await load(defaultTank(),2,false);
    if (!loaded) {
        $('open').disabled = false;
        $('download').disabled = $('install').disabled = true;
    }
}
start().catch(e => {
    $('loading').hidden = true;
    $('hide').onclick = () => $('notice').hidden = true;
    failure(e);
});
