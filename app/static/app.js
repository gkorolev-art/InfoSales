'use strict';
const $ = (s, root=document) => root.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const n = (v, digits=0) => v == null ? 'Нет данных' : Number(v).toLocaleString('ru-RU',{maximumFractionDigits:digits});
const fmt = {classic:'Прямая реклама',bumper:'Заставки',integration:'Интеграции',sponsorship_other:'Прочее спонсорство',crm:'У «Эвереста»'};
const kinds = {brand:'Бренд',advertiser:'Рекламодатель',research:'Новый бренд'};
const factKinds = {website:'Сайт',legal_entity:'Юрлицо',contact:'Другой рабочий контакт',executive:'Руководитель',executive_contact:'Рабочий контакт руководителя',marketing_contact:'Контакт маркетинга',employee_contact:'Рабочий профиль сотрудника',positioning:'Позиционирование',usp:'УТП',ambassador:'Амбассадор',news:'Новости',industry:'Отрасль',company_overview:'О компании',audience:'Целевая аудитория',competitor:'Конкурент',media_campaign:'Медиакампания',media_spend:'Рекламные расходы',finance_company:'Финансы юрлица',finance_group:'Финансы группы',strategy:'Стратегическое событие',analysis:'Вывод',note:'Заметка',search_result:'Результат поиска'};
const monthNames=['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'];
const icons={search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',database:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',message:'<path d="M21 11a8 8 0 0 1-8 8H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/>',chart:'<path d="M4 20V4m0 16h17M8 16v-4m5 4V8m5 8V5"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v1"/>',file:'<path d="M14 3H5v18h14V8zM14 3v6h5M8 13h8m-8 4h6"/>',users:'<circle cx="9" cy="8" r="3"/><path d="M3 20v-3a6 6 0 0 1 12 0v3M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5"/>',link:'<path d="M9 15l6-6m-7 3-2 2a4 4 0 0 0 6 6l3-3m-3-9 2-2a4 4 0 0 1 6 6l-3 3"/>',download:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',plus:'<path d="M12 5v14M5 12h14"/>',check:'<path d="m5 12 4 4L20 5"/>',globe:'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>'};
const icon=name=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]||icons.info}</svg>`;
document.querySelectorAll('[data-icon]').forEach(x=>x.innerHTML=icon(x.dataset.icon));
const state={meta:null,card:null,tab:'placements',format:'classic',start:202501,end:202512,jobTimer:null,researchJob:null,viewVersion:0,selectedCompetitors:[],manualCompetitors:false,competitors:null,taskStarted:Date.now(),searchSeq:0};
const main=$('#main');

async function api(url, data, method='POST') {
  const res=await fetch(url,data===undefined?{}:{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  if(!res.ok){let msg='Не удалось выполнить запрос';try{const e=await res.json();msg=Array.isArray(e.detail)?e.detail.map(x=>x.msg).join('. '):e.detail||msg;}catch{}const error=new Error(msg);error.budgetBlocked=res.headers.get('X-InfoSales-Error')==='budget_blocked';throw error;}
  return res.json();
}
function toast(message){$('#toast').textContent=message;$('#toast').style.display='block';clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').style.display='none',5500);}
function track(name,value=''){api('/api/events',{name,entity_id:state.card?.entity.id||null,value:String(value)}).catch(()=>{});}
function setNav(action){
  document.querySelectorAll('.nav-item').forEach(item=>{
    const active=item.dataset.action===action;
    item.classList.toggle('active',active);
    if(active)item.setAttribute('aria-current','page');
    else item.removeAttribute('aria-current');
  });
}
function notice(text,amber=false){return `<div class="notice ${amber?'amber':''}">${icon('info')}<div>${text}</div></div>`;}
function empty(title,text,action=''){return `<div class="empty">${icon('search')}<h3>${esc(title)}</h3><p>${esc(text)}</p>${action}</div>`;}
function monogram(name){return esc(name.replace(/[«»"()]/g,'').trim().slice(0,2).toUpperCase());}
function periodText(p){const s=String(p);return `${monthNames[Number(s.slice(4))-1]} ${s.slice(0,4)}`;}
function date(v){if(!v)return 'не указана';return new Date(v).toLocaleDateString('ru-RU');}
function link(url,label,cls=''){try{const u=new URL(url);if(!['http:','https:'].includes(u.protocol))return esc(label);}catch{return esc(label);}return `<a class="${cls}" href="${esc(url)}" target="_blank" rel="noopener noreferrer" data-source="true">${esc(label)}</a>`;}
function searchForm(id='brand-search',small=false){return `<form class="search-wrap ${small?'mobile-search':''}" data-form="search" autocomplete="off"><div class="search-box">${icon('search')}<input id="${id}" name="q" placeholder="${small?'Добавить конкурента':'Название бренда или рекламодателя'}" aria-label="${small?'Поиск конкурента':'Поиск бренда'}" role="combobox" aria-expanded="false" aria-controls="${id}-results" maxlength="120" required><button class="button primary" type="submit">Найти</button></div><div class="search-results" id="${id}-results" hidden></div></form>`;}

async function home(){
  state.viewVersion++;
  stopResearchIndicator();
  state.card=null;
  setNav('home');
  history.replaceState(null,'','/');
  main.innerHTML=`<section class="hero"><h1>Поиск бренда</h1>${searchForm()}</section>
    <div class="section-title"><h2>Недавние карточки</h2></div>
    <div class="brand-grid" id="brand-grid" aria-live="polite">Загружаем карточки…</div>`;
  const grid=$('#brand-grid');
  const rows=await api('/api/recent');
  if(!grid.isConnected)return;
  grid.innerHTML=rows.length?rows.slice(0,4).map(e=>`<button class="brand-card" data-action="open" data-id="${esc(e.id)}"><span class="monogram">${monogram(e.name)}</span><strong>${esc(e.name)}</strong><small>${esc(kinds[e.kind])}</small></button>`).join(''):'<p class="muted">Здесь появятся открытые карточки.</p>';
}

async function search(input, submitted=false){
  const box=input.closest('form').querySelector('.search-results');const q=input.value.trim();
  const seq=++state.searchSeq;
  if(q.length<2){box.hidden=true;input.setAttribute('aria-expanded','false');return;}
  box.hidden=false;box.innerHTML='<div class="results-heading">Ищем в загруженных данных…</div>';input.setAttribute('aria-expanded','true');
  try{
    const r=await api('/api/search?q='+encodeURIComponent(q));if(seq!==state.searchSeq || !box.isConnected || q!==input.value.trim())return;
    const competitor=input.closest('form').dataset.form==='competitor-search';
    if(submitted && !competitor && !r.results.length){
      await researchNewBrand(q);
      return;
    }
    box.innerHTML=`<div class="results-heading">${r.results.length?'Выберите нужную запись. Бренд и вся группа — разные срезы.':'Совпадений в медиабазе не найдено'}</div>`+r.results.map(e=>`<button type="button" class="search-result" data-action="${competitor?'add-competitor':'open'}" data-id="${e.id}"><span>${esc(e.name)}<small>${esc(e.category||'Товарная категория не определена')}</small></span><span class="pill">${esc(kinds[e.kind])}</span></button>`).join('')+(!competitor?`<button type="button" class="search-result" data-action="draft" data-name="${esc(q)}"><span>Исследовать «${esc(q)}»<small>Поиск по открытым источникам</small></span>${icon('plus')}</button>`:'');
  }catch(e){if(e.budgetBlocked)budgetDialog();else if(!box.isConnected)toast(e.message);else box.innerHTML=`<div class="results-heading">${esc(e.message)}</div>`;}
}

async function openCard(id,keepTab=false){
  const view=++state.viewVersion;
  if(state.card?.entity.id!==id)stopResearchIndicator();
  if(!keepTab){state.tab='placements';state.competitors=null;state.selectedCompetitors=[];state.manualCompetitors=false;state.taskStarted=Date.now();}
  if(state.researchJob?.entityId!==id){
    main.innerHTML='<div class="page-loading">Загружаем карточку…</div>';
  }
  setNav('home');
  const card=await api(`/api/entities/${encodeURIComponent(id)}?start=${state.start}&end=${state.end}`);
  if(view!==state.viewVersion)return false;
  state.card=card;
  if(!keepTab && card.entity.kind==='research')state.tab='brand';
  const blocks=card.report.blocks;
  if(!blocks.some(x=>x.kind===state.format))state.format=blocks.find(x=>x.kind==='classic')?.kind||blocks[0]?.kind||'classic';
  history.replaceState(null,'',`/?entity=${id}&start=${state.start}&end=${state.end}`);renderCard();
  const pending=card.jobs.find(x=>['queued','running'].includes(x.status));
  if(pending)watchResearch(pending.id, id);
  else if(state.researchJob?.entityId!==id || state.researchJob.id!==null)stopResearchIndicator();
  return true;
}
function renderCard(){
  const {entity:e,facts,report:r,jobs}=state.card;const reviewed=facts.filter(f=>!['rejected','candidate'].includes(f.status));const website=reviewed.find(f=>f.kind==='website');
  main.innerHTML=`<div class="card-head"><div class="card-identity"><span class="monogram">${monogram(e.name)}</span><div><div class="eyebrow">КАРТОЧКА ${e.kind==='advertiser'?'РЕКЛАМОДАТЕЛЯ':'БРЕНДА'}</div><h1>${esc(e.name)}</h1><div class="meta-line"><span class="pill purple">${esc(kinds[e.kind])}</span><span>${esc(e.category||'Категория не определена')}</span>${website?link(website.value,'Официальный сайт'):''}</div></div></div><div class="head-buttons"><button class="button" data-action="home">${icon('search')}Другой бренд</button><button class="button primary" data-action="research" ${state.researchJob?.entityId===e.id?'disabled':''}>${icon('globe')}${state.meta.search_enabled?'Обновить сведения':'Найти сведения'}</button></div></div>
  <div class="scope-note">${e.kind==='brand'?'Срез по упоминанию бренда в выгрузке, включая совместные размещения. Каждая строка учитывается один раз; объёмы разных брендов нельзя просто складывать.':e.kind==='advertiser'?'Срез по рекламодателю из выгрузки: может включать несколько брендов и юрлиц. Связь с конкретным ИНН не установлена автоматически.':'Связь с рекламодателем в медиабазе пока не установлена. Отсутствие среза не означает отсутствие рекламы.'}</div>
  ${e.kind==='research' && ['completed','partial'].includes(jobs[0]?.status) && Number(jobPayload(jobs[0]).sources)>0 && state.tab!=='competitors'?'<section class="panel"><h2>Посмотрите размещения конкурента</h2><p>Выберите товарную категорию и бренд из медиабазы.</p><button class="button primary" data-action="tab" data-tab="competitors">Выбрать категорию и конкурента</button></section>':''}
  <div class="tabs" role="tablist" aria-label="Разделы карточки">${[['placements','Размещения'],['brand','Контекст бренда'],['contacts','Контакты'],['competitors','Конкуренты'],['evidence','Источники']].map(([id,label])=>`<button class="tab ${state.tab===id?'active':''}" data-action="tab" data-tab="${id}" role="tab" aria-selected="${state.tab===id}">${label}${id==='contacts'&&reviewed.some(f=>['contact','marketing_contact','executive_contact','employee_contact'].includes(f.kind))?' · '+reviewed.filter(f=>['contact','marketing_contact','executive_contact','employee_contact'].includes(f.kind)).length:''}</button>`).join('')}</div><div id="tab-content"></div>`;
  if(state.tab==='placements')renderPlacements();
  if(state.tab==='brand')renderBrand();
  if(state.tab==='contacts')renderContacts();
  if(state.tab==='evidence')renderEvidence();
  if(state.tab==='competitors')renderCompetitors();
}
function filters(){return `<form class="filters" data-form="period"><div class="filter-fields"><label>С <input type="month" name="start" value="${String(state.start).slice(0,4)}-${String(state.start).slice(4)}" min="2024-01" max="2026-12" required></label><label>По <input type="month" name="end" value="${String(state.end).slice(0,4)}-${String(state.end).slice(4)}" min="2024-01" max="2026-12" required></label><button class="button small" type="submit">Применить</button><button class="button small quiet" type="button" data-action="preset">Янв–сен 2026</button></div><div class="filter-caption">${periodText(state.start)} — ${periodText(state.end)}</div></form>`;}
function coverageNotice(){
  const kind=state.format==='crm'?'crm':state.format==='classic'?'classic':'sponsorship';const sources=state.card.report.coverage.filter(x=>x.kind===kind);const requested=[];for(let p=state.start;p<=state.end;){requested.push(`${Math.floor(p/100)}-${String(p%100).padStart(2,'0')}`);p=p%100===12?(Math.floor(p/100)+1)*100+1:p+1;}
  const have=new Set(sources.flatMap(x=>x.periods));const missing=requested.filter(x=>!have.has(x));
  return missing.length?notice(`Часть периода не покрыта источником: ${missing.map(esc).join(', ')}. Пустые месяцы не считаются нулевой активностью.`,true):'';
}
function renderPlacements(){
  const r=state.card.report;const b=r.blocks.find(x=>x.kind===state.format);const box=$('#tab-content');
  box.innerHTML=filters()+`<div class="format-tabs">${Object.entries(fmt).map(([k,label])=>`<button class="format-button ${state.format===k?'active':''}" data-action="format" data-format="${k}">${label}</button>`).join('')}<button class="format-button ${state.format==='digital'?'active':''}" data-action="format" data-format="digital">Digital-видео</button></div>`;
  if(state.format==='digital'){box.innerHTML+=empty('Digital-источник ещё не загружен','В доступных файлах «ВКР» нет выгрузки мониторинга digital-видео. Проверить активность бренда и конкурентов в digital пока нельзя.');return;}
  if(r.status==='unmatched'){box.innerHTML+=empty('Связь с медиабазой не установлена','Сначала найдите соответствующий бренд или рекламодателя в поиске. Не связывайте компании только по похожему названию.',`<button class="button" data-action="home">Вернуться к поиску</button>`);return;}
  box.innerHTML+=coverageNotice();
  if(!b){box.innerHTML+=`<div style="margin-top:18px">${empty('Размещения не обнаружены','В выбранном источнике и периоде нет записей по этой карточке. Это не доказывает отсутствие рекламы на рынке.',`<button class="button primary" data-action="tab" data-tab="competitors">Посмотреть конкурентов</button>`)}</div>`;return;}
  const crm=b.kind==='crm', shared=b.kind==='classic', integral=['integration','sponsorship_other'].includes(b.kind);
  if(crm)box.innerHTML+=notice('Суммы из собственной CRM-выгрузки, без НДС. Статус факта, плана и отмены не передан: это не подтверждённые расходы клиента на всём рынке.',true);
  const metrics=[['Количество выходов',n(b.quantity,2),'Сумма поля количества, не число строк'],[crm?'Каналы / площадки':'Телеканалы',n(b.channels),'В выбранном источнике и периоде'],crm?['Сумма по выгрузке',n(b.amount)+' ₽','Без НДС · статус размещений требует проверки']:shared?['Рейтинговые пункты 25–49',n(b.common_tvr,2),'Аудитория 25–49 · эквивалент 20 секунд']:['Программы',n(b.programmes),'По нормализованным названиям']];
  box.innerHTML+=`<div class="kpis">${metrics.map(([l,v,h])=>`<div class="kpi"><div class="kpi-label">${esc(l)}</div><div class="kpi-value">${esc(v)}</div><div class="kpi-note">${esc(h)}</div></div>`).join('')}</div><div class="two-columns"><div><section class="panel"><div class="panel-head"><div><h2>Распределение по каналам</h2><p>${crm?'Собственные размещения «Эвереста»':'Рыночный ТВ-мониторинг'} · ${esc(fmt[b.kind])}</p></div><span class="pill">${n(b.channels)} каналов</span></div>${channelTable(b,crm,shared)}<div class="coverage">Доли рассчитаны по количеству выходов в этом срезе.</div></section>
  ${b.by_programme.length?`<section class="panel"><div class="panel-head"><div><h2>Проекты и программы</h2><p>До 30 строк с наибольшим количеством выходов</p></div></div>${table(['Программа','Канал / формат','Выходы'],b.by_programme.map(x=>[esc(x.programme),`${esc(x.channel)}<small>${esc(x.format)}</small>`,n(x.quantity,2)]),[2])}</section>`:''}</div><div><section class="panel"><h2>Активность по месяцам</h2><p class="muted" style="font-size:13px">Количество выходов · ${esc(fmt[b.kind])}</p>${chart(b.by_month)}<div class="chart-total">${periodText(b.first_period)} — ${periodText(b.last_period)}</div></section><section class="panel"><h2>Коротко для встречи</h2><ul class="brief-lines"><li>В выбранном источнике найдены записи на <strong>${n(b.channels)} каналах</strong>.</li><li>Первый канал по количеству выходов: <strong>${esc(b.by_channel[0]?.channel||'—')}</strong>.</li><li>${integral?'Для интеграций основной показатель — число выходов. Длительность и рейтинги не используются для оценки бюджета.':'Количество выходов не является уникальным охватом. Денежные расходы рынка по этим данным не определяются.'}</li><li>Уточните у клиента задачи кампании, целевую аудиторию и планы на следующий период.</li></ul></section><section class="panel"><h3>Проверить и сохранить</h3><p class="muted" style="font-size:13px">${n(b.records)} исходных строк в расчёте. Источник можно проверить в отдельном разделе.</p><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="button small" data-action="tab" data-tab="evidence">${icon('file')}Источники</button><a class="button small" href="/api/entities/${state.card.entity.id}/export?start=${state.start}&end=${state.end}">${icon('download')}JSON</a><button class="button small" data-action="print">Печать / PDF</button></div></section></div></div>
  ${!crm?notice('Байинговые рейтинги Sales TVR рассчитаны на аудиториях отдельных каналов. Сравнение на общей аудитории доступно только для прямой рекламы, по показателю 25–49.'):''}`;
}
function channelTable(b,crm,shared){return table(['Канал','Выходы',crm?'Сумма без НДС':shared?'Пункты 25–49':'Sales TVR¹','Доля выходов'],b.by_channel.map(x=>[`${esc(x.channel)}<small>${esc(x.holding)}</small>`,n(x.quantity,2),crm?n(x.amount)+' ₽':n(shared?x.common_tvr:x.sales_tvr,2),`${b.quantity? n((x.quantity||0)/b.quantity*100,1)+' %':'—'}<div class="share"><i style="width:${b.quantity?Math.min(100,(x.quantity||0)/b.quantity*100):0}%"></i></div>`]),[1,2,3]);}
function table(headers,rows,numeric=[]){return `<div class="table-wrap"><table><thead><tr>${headers.map((h,i)=>`<th class="${numeric.includes(i)?'num':''}">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map((v,i)=>`<td class="${numeric.includes(i)?'num':''}">${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;}
function chart(rows){const max=Math.max(...rows.map(x=>x.quantity||0),1);return `<div class="chart" role="img" aria-label="Выходы по месяцам: ${esc(rows.map(x=>`${monthNames[x.month-1]} ${x.year}: ${n(x.quantity,2)}`).join('; '))}">${rows.map(x=>`<div class="chart-slot" title="${esc(`${monthNames[x.month-1]} ${x.year}: ${n(x.quantity,2)}`)}"><div class="chart-track"><div class="chart-bar" style="height:${Math.max(1,(x.quantity||0)/max*100)}%"></div></div><small>${monthNames[x.month-1]}</small>${rows.some(r=>r.year!==rows[0].year)?`<small>${x.year}</small>`:''}</div>`).join('')}</div>`;}
function factHtml(f){const status={candidate:['Требует проверки','amber'],manual:['Добавлено участником','purple'],prepared:['Проверено при подготовке','green'],reviewed:['Проверено участником','green'],rejected:['Отклонено','']};const [label,cls]=status[f.status]||['Не проверено','amber'];return `<article class="fact"><div class="fact-label"><span>${esc(f.kind==='employee_contact'?'Сотрудник · '+f.label:f.kind==='analysis'?'Вывод':f.label||factKinds[f.kind])}</span><span class="pill ${cls}">${label}</span></div><div class="fact-value">${['website','employee_contact'].includes(f.kind)?link(f.value,f.value):esc(f.value)}${f.inn?`<div style="margin-top:5px;font-size:14px">ИНН ${esc(f.inn)}${f.kind==='legal_entity' && /^\d{10}$/.test(f.inn)?' · '+link('https://bo.nalog.gov.ru/search?query='+encodeURIComponent(f.inn),'Отчётность в ГИР БО') :''}</div>`:''}</div>${f.evidence?`<div class="fact-evidence">${esc(f.evidence)}</div>`:''}<div class="fact-source">${link(f.url,'Открыть источник')}${f.published_at?`<span>Опубликовано: ${date(f.published_at)}</span>`: ''}<span>Получено: ${date(f.checked_at)}</span>${f.reviewed_at?`<span>Проверено: ${date(f.reviewed_at)}</span>`:''}</div>${f.status!=='rejected'?`<div class="fact-actions no-print">${f.status!=='reviewed'?`<button class="text-button" data-action="review" data-fid="${esc(f.id)}" data-status="reviewed">Подтвердить по источнику</button>`:''}<button class="text-button" data-action="review" data-fid="${esc(f.id)}" data-status="rejected">Отклонить</button></div>`:''}</article>`;}
const missingSource = '<p class="muted">Информация не найдена в открытых источниках.</p>';

function briefMedia(report){
  const blocks=report.blocks.filter(block=>block.kind!=='crm');
  const channels=blocks.map(block=>{
    const names=block.by_channel.slice(0,3).map(channel=>esc(channel.channel)).join(', ');
    return `<li><strong>${esc(fmt[block.kind])}</strong> · ${n(block.quantity,2)} выходов${names?` · лидеры по выходам: ${names}`:''}</li>`;
  });
  return `<p>Период среза медиабазы: ${periodText(state.start)} — ${periodText(state.end)}.</p>
    ${channels.length?`<ul class="brief-lines">${channels.join('')}</ul>`:'<p class="muted">ТВ-размещения по этой карточке за выбранный период не найдены.</p>'}
    <p class="muted">В медиабазе доступны форматы и количество выходов на ТВ. Общий медиа-сплит и рейтинг каналов по затратам по этим данным определить нельзя.</p>
    <button class="button small" data-action="tab" data-tab="placements">Открыть срез размещений</button>`;
}

function renderBrand(){
  const {entity, facts, report}=state.card;
  const visible=facts.filter(fact=>fact.status!=='rejected');
  const since=new Date();
  since.setUTCFullYear(since.getUTCFullYear()-1);
  const recent=new Set(visible.filter(fact=>fact.published_at >= since.toISOString().slice(0,10)));
  const section=(title, kinds, options={})=>{
    const entries=visible.filter(fact=>kinds.includes(fact.kind) && (!options.recent || recent.has(fact)));
    return `<section class="panel"><h3>${title}</h3>${options.intro||''}
      ${entries.length?entries.map(factHtml).join(''):missingSource}</section>`;
  };
  const briefKinds=new Set(['industry','company_overview','website','legal_entity','executive','audience','positioning','usp','ambassador','media_campaign','media_spend','finance_company','finance_group','strategy','news','analysis','note']);
  const sources=new Map(visible.filter(fact=>briefKinds.has(fact.kind)).map(fact=>[fact.url,fact.label||factKinds[fact.kind]]));
  const links=[...sources].map(([url,label])=>`<li>${link(url,label)}</li>`);
  $('#tab-content').innerHTML=`
    <div class="section-title"><div><h2>Корпоративная справка</h2><p>${esc(entity.name)} · просмотрено ${date(new Date())}</p></div>
      <button class="button small" data-action="add-fact">${icon('plus')}Добавить сведения</button></div>
    ${section('Краткий обзор отрасли',['industry'])}
    ${section('О компании',['company_overview','website','legal_entity','executive','note'])}
    ${section('Целевая аудитория',['audience'])}
    ${section('Позиционирование, УТП и амбассадоры',['positioning','usp','ambassador'])}
    ${section('Медиа-сплит, рекламные бюджеты и каналы',['media_campaign','media_spend'],{intro:briefMedia(report)})}
    ${section('Финансовые показатели основного юрлица',['finance_company'],{intro:'<p class="muted">Отчётность в ГИР БО открывается по ИНН в разделе «О компании».</p>'})}
    ${section('Финансовые показатели холдинга',['finance_group'],{intro:'<p class="muted">Раздел применим при наличии сводной отчётности группы.</p>'})}
    ${section('Стратегические изменения за два года',['strategy'])}
    ${section('Новости и выводы за последние 12 месяцев',['news','analysis'],{recent:true})}
    <section class="panel"><h3>Основные источники</h3>${links.length?`<ul class="brief-lines">${links.join('')}</ul>`:missingSource}</section>`;
}
function renderContacts(){const contacts=state.card.facts.filter(f=>['contact','marketing_contact','executive_contact','employee_contact'].includes(f.kind)&&f.status!=='rejected');
  const priority=f=>f.kind==='marketing_contact'?0:f.origin==='official_site'?1:f.kind==='employee_contact'?2:3;
  const facts=contacts.sort((a,b)=>priority(a)-priority(b));$('#tab-content').innerHTML=`<div><section class="panel"><div class="panel-head"><div><h2>Контакты и точки входа</h2><p>Роль сотрудника и актуальность связи нужно проверять отдельно</p></div><button class="button small" data-action="add-fact" data-kind="contact">${icon('plus')}Добавить</button></div>${facts.some(f=>f.kind==='marketing_contact')?'':notice('Прямой контакт отдела маркетинга пока не найден.',true)}${facts.length?facts.map(factHtml).join(''):empty('Контакты ещё не найдены','Начните с официального раздела контактов. Если маркетинга нет — проверьте PR, партнёрства и профессиональные профили сотрудников.',`<button class="button" data-action="research">Найти контакты</button>`)}</section></div>`;}
function renderEvidence(){const r=state.card.report;$('#tab-content').innerHTML=`<div class="panel"><div class="panel-head"><div><h2>Источники и покрытие</h2><p>Дата загрузки базы: ${date(state.meta.imported_at)}. Период размещений указан отдельно.</p></div><button class="button small" data-action="sources">Все источники</button></div>${r.coverage.map(s=>`<div class="coverage-row"><strong>${esc(s.file)}</strong><small>${s.periods.length?periodText(Number(s.periods[0].replace('-','')))+' — '+periodText(Number(s.periods.at(-1).replace('-',''))):'Период не определён'} · ${n(s.rows)} строк · ${s.kind==='crm'?'собственная CRM-выгрузка':'рыночный мониторинг'}</small></div>`).join('')}${notice('Данные digital отсутствуют. Поля ИНН в медиавыгрузках нет. Соответствие названия рекламодателя юридическому лицу требует отдельной проверки.')}</div><section class="panel"><h2>Веб-источники и сохранённые сведения</h2><p class="muted" style="font-size:14px">Поисковые выдержки и извлечённые моделью сведения требуют проверки. Отклонённые записи остаются в истории.</p>${state.card.facts.length?state.card.facts.map(factHtml).join(''):'<p class="muted">Источники пока не добавлены.</p>'}</section>${r.samples?.length?`<section class="panel"><h2>Исходные строки</h2><p class="muted" style="font-size:13px">Последние 100 строк выбранного периода. Полный срез доступен в исходных Excel; расчёты используют все подходящие строки.</p>${table(['Файл / строка','Период','Бренд / рекламодатель','Канал','Формат','Выходы'],r.samples.map(x=>[`${esc(x.source)}<small>Строка ${x.source_row}</small>`,periodText(x.year*100+x.month),`${esc(x.brand||'Бренд не указан')}<small>${esc(x.advertiser)}</small>`,esc(x.channel),esc(fmt[x.kind]||x.format),n(x.quantity,2)]),[5])}</section>`:''}`;}
async function renderCompetitors(){const container=$('#tab-content');container.innerHTML=filters()+'<div class="page-loading">Подбираем конкурентов…</div>';try{const e=state.card.entity;const data=await api(`/api/entities/${e.id}/competitors?start=${state.start}&end=${state.end}&manual=${state.manualCompetitors}&ids=${state.selectedCompetitors.join(',')}`);if(!container.isConnected||state.tab!=='competitors'||state.card?.entity.id!==e.id)return;state.competitors=data;
  container.innerHTML=filters()+`<section class="panel"><div class="panel-head"><div><h2>Сравнение с конкурентами</h2><p>${esc(data.basis||'Сравнение по доступным данным')}</p></div><span class="pill">${esc(e.category||'Категория не задана')}</span></div>${e.kind==='research'?'<form class="field-grid" data-form="competitor-category"><label class="field">Товарная категория<select name="category"><option value="">Выберите категорию</option></select></label><label class="field">Конкурент<select name="competitor" disabled><option value="">Выберите бренд</option></select></label><div><button class="button primary" type="submit" disabled>Посмотреть срез</button></div><div class="form-error" role="alert"></div></form>':''}<div class="competitor-controls">${searchForm('competitor-search',true)}<button class="button small" data-action="reset-competitors">Сбросить выбор</button></div><div class="tag-list">${data.candidates.map(c=>`<span class="competitor-chip">${esc(c.name)}<button data-action="remove-competitor" data-id="${c.id}" aria-label="Убрать ${esc(c.name)}">✕</button></span>`).join('')}</div>${data.rows?.length&&data.candidates.length?table(['Бренд / рекламодатель','Прямая: выходы','Прямая: пункты 25–49','Заставки: выходы','Интеграции: выходы'],data.rows.map(x=>{const m=k=>x.metrics.find(z=>z.kind===k);return [`${esc(x.entity.name)}${x.entity.id===e.id?'<small>Исследуемая компания</small>':`<small>${kinds[x.entity.kind]} · <a href="/?entity=${x.entity.id}&start=${state.start}&end=${state.end}" data-action="open" data-id="${x.entity.id}">Открыть карточку</a></small>`}`,n(m('classic')?.quantity),n(m('classic')?.common_tvr,2),n(m('bumper')?.quantity),n(m('integration')?.quantity)];}),[1,2,3,4]):empty('Состав сравнения пока не определён','Укажите конкурентов через поиск. Если записей по ним нет в базе, сравнение размещений недоступно.')}<div style="margin-top:18px">${notice('Сравнивайте одинаковый уровень: бренд с брендом, рекламодателя с рекламодателем. Не включайте бренд и его группу одновременно. «Нет данных» не означает нулевую активность.')}</div><div class="coverage">Общий доступный период ТВ-мониторинга: январь 2025 — сентябрь 2026. Для прямой рекламы также доступен 2024 год. Digital-сравнение недоступно.</div></section>`;
  const openCompetitors=state.card.facts.filter(fact=>fact.kind==='competitor'&&fact.status!=='rejected');
  if(openCompetitors.length)container.insertAdjacentHTML('beforeend',`<section class="panel"><h3>Конкуренты по открытым источникам</h3>${openCompetitors.map(factHtml).join('')}</section>`);
  const f=$('#competitor-search')?.closest('form');if(f)f.dataset.form='competitor-search';
  const category=$('[name=category]',container);
  if(category)for(const label of await api('/api/competitor-options'))category.add(new Option(label,label));
}catch(e){container.innerHTML=empty('Не удалось получить сравнение',e.message);}}

async function sources(){state.viewVersion++;state.card=null;stopResearchIndicator();setNav('sources');history.replaceState(null,'','/');const m=state.meta;main.innerHTML=`<div class="section-title"><div><div class="eyebrow">ПРОЗРАЧНОСТЬ РАСЧЁТОВ</div><h1>Источники данных</h1><p>Загружено ${date(m.imported_at)} · исходные файлы не изменяются</p></div></div><div class="sources-grid">${m.sources.map(s=>`<article class="source-card"><span class="pill ${s.kind==='crm'?'amber':'purple'}">${s.kind==='crm'?'Собственная CRM':'Мониторинг Mediascope'}</span><h3 style="margin-top:14px">${esc(s.file)}</h3><dl><dt>Строк в расчёте</dt><dd>${n(s.rows)}</dd><dt>Период</dt><dd>${periodText(Number(s.periods[0]?.replace('-','')))} — ${periodText(Number(s.periods.at(-1)?.replace('-','')))}</dd><dt>Пустые строки пропущены</dt><dd>${n(s.excluded.empty||0)}</dd><dt>Некорректный период</dt><dd>${n(s.excluded.invalid_period||0)}</dd><dt>Без рекламодателя</dt><dd>${n(s.excluded.missing_advertiser||0)}</dd></dl>${notice(s.kind==='crm'?'Суммы без НДС. Статус факта/плана требует проверки.':'Рейтинги и выходы не являются денежным бюджетом.')}</article>`).join('')}<article class="source-card"><span class="pill amber">Не загружено</span><h3 style="margin-top:14px">Digital-видео</h3><p class="muted" style="font-size:14px">Отдельный мониторинг digital-видео не передан. В CRM есть отдельные интернет-опции, но они не описывают размещения на рынке.</p></article></div><div class="panel" style="margin-top:22px"><h2>Правила обработки</h2><ul class="brief-lines"><li>Названия рекламодателей связываются по справочнику ВИМБ–Palomars. Неоднозначные соответствия не объединяются автоматически.</li><li>Разные форматы месяцев приводятся к единому виду. Отсутствующие показатели остаются отсутствующими.</li><li>Повторные показы не удаляются как дубликаты по одному лишь названию программы.</li><li>Справочник товарных категорий для пилота заполнен вручную. Он не использует категории телепрограмм.</li><li>Импорт заменяет снимок целиком и не накапливает повторные загрузки файлов.</li></ul></div>${m.can_export?'<div class="panel"><h2>Для организатора UX-теста</h2><p class="muted" style="font-size:14px">Выгрузки содержат коды участников, действия, время и отзывы.</p><div style="display:flex;gap:12px"><a class="button" href="/api/admin/export/events">Журнал действий CSV</a><a class="button" href="/api/admin/export/feedback">Отзывы CSV</a></div></div>':''}`;

}

async function recent(){state.viewVersion++;state.card=null;stopResearchIndicator();setNav('recent');history.replaceState(null,'','/');const rows=await api('/api/recent');main.innerHTML=`<div class="section-title"><div><div class="eyebrow">ИСТОРИЯ РАБОТЫ</div><h1>Недавние карточки</h1><p>Общая история открытых карточек в этом пространстве</p></div></div>${rows.length?rows.map(e=>`<button class="list-button" data-action="open" data-id="${e.id}"><span class="monogram">${monogram(e.name)}</span><span><strong>${esc(e.name)}</strong><small>${kinds[e.kind]} · открыта ${date(e.updated_at)}</small></span></button>`).join(''):empty('История пока пуста','Найдите бренд и откройте его карточку.')}`;}
function modal(title,html){$('#modal-title').textContent=title;$('#modal-body').innerHTML=html;if(!$('#modal').open)$('#modal').showModal();}
function budgetDialog(){
  modal('Запрос заблокирован',`<p>Исследование недоступно из-за ограничений бюджета.</p>
    <div class="modal-actions"><button class="button primary" data-action="close-modal">Понятно</button></div>`);
}
function addFact(kind='website'){modal('Добавить сведения с источником',`<form data-form="fact"><div class="field-grid"><label class="field">Тип сведений<select name="kind">${Object.entries(factKinds).filter(([k])=>k!=='search_result').map(([k,v])=>`<option value="${k}" ${k===kind?'selected':''}>${v}</option>`).join('')}</select></label><label class="field">Название поля<input name="label" placeholder="Например, реклама и маркетинг" maxlength="160" required></label></div><label class="field">Сведения<textarea name="value" maxlength="2000" placeholder="Что именно подтверждается источником" required></textarea></label><label class="field">Ссылка на источник<input type="url" name="url" placeholder="https://…" maxlength="2000" required></label><label class="field">ИНН, если добавляете юрлицо<input name="inn" inputmode="numeric" maxlength="12" placeholder="10 или 12 цифр"><small>ИНН проверяется по контрольным цифрам. Это не проверка связи юрлица с брендом.</small></label><label class="field">Дата публикации (для новостей, стратегических событий и выводов)<input type="date" name="published_at"></label><label class="field">Пояснение или выдержка<textarea name="evidence" maxlength="500" placeholder="Роль юрлица, должность сотрудника, дата кампании…"></textarea></label><div class="modal-actions"><button type="button" class="button" data-action="close-modal">Отмена</button><button class="button primary" type="submit">Сохранить</button></div><div class="form-error muted" role="alert"></div></form>`);}
function feedback(){modal('Как прошла работа со справкой?',`<p class="feedback-intro">Отзыв сохранится под кодом ${esc(state.meta.actor)}${state.card?' и будет связан с текущей карточкой':''}. Не указывайте пароли или личные сведения.</p><form data-form="feedback"><label class="field">Какую задачу выполняли?<select name="task"><option>Подготовиться к встрече со знакомым брендом</option><option>Изучить нового рекламодателя</option><option>Найти аргументы через конкурентов</option><option>Другая задача</option></select></label><div class="field-grid"><label class="field">Удалось выполнить задачу?<select name="success"><option value="yes">Да</option><option value="partial" selected>Частично</option><option value="no">Нет</option></select></label><label class="field">Насколько полезна справка?<select name="rating" required><option value="">Выберите оценку</option>${[1,2,3,4,5].map(x=>`<option value="${x}">${x} из 5</option>`).join('')}</select></label></div><label class="field">Что помогло, что мешало, чего не хватило?<textarea name="comment" maxlength="3000" placeholder="Например, не понял разницу между брендом и рекламодателем"></textarea></label><div class="modal-actions"><button type="button" class="button" data-action="close-modal">Отмена</button><button class="button primary" type="submit">Отправить отзыв</button></div><div class="form-error" role="alert"></div></form>`);}
function researchDialog(){
  const enabled=state.meta.search_enabled;
  modal(enabled?'Обновить сведения о бренде':'Добавить сведения о бренде',`
    ${enabled?'':'<p class="muted">Автоматический поиск недоступен. Можно добавить сведения со ссылкой на источник.</p>'}
    <div class="modal-actions">
      <button class="button" data-action="add-fact">Добавить сведения</button>
      ${enabled?'<button class="button primary" data-action="start-research">Запустить исследование</button>':''}
    </div>`);
}

async function researchNewBrand(name){
  const entity=await api('/api/profiles',{name});
  if(!await openCard(entity.id))return;
  if(state.card.jobs.length)return;
  if(state.meta.search_enabled)await startResearch(entity.id);
  else await researchDialog();
}

function stopResearchIndicator(){
  clearTimeout(state.jobTimer);
  state.researchJob=null;
  $('#research-indicator').hidden=true;
  $('[data-action="research"]',main)?.removeAttribute('disabled');
}

function watchResearch(id, entityId){
  if(state.researchJob?.id===id)return;
  clearTimeout(state.jobTimer);
  const job={id,entityId};
  state.researchJob=job;
  $('#research-indicator').hidden=false;
  $('[data-action="research"]',main)?.setAttribute('disabled','');
  pollJob(job);
}

async function startResearch(entityId){
  if(state.researchJob?.entityId===entityId)return;
  const starting={id:null,entityId};
  state.researchJob=starting;
  $('#modal').close();
  $('#research-indicator').hidden=false;
  $('[data-action="research"]',main)?.setAttribute('disabled','');
  try{
    const job=await api(`/api/entities/${entityId}/research`,{});
    if(state.researchJob===starting)watchResearch(job.id,entityId);
  }catch(error){
    if(state.researchJob!==starting)return;
    stopResearchIndicator();
    if(error.budgetBlocked)budgetDialog();
    else toast('Не удалось запустить исследование. Попробуйте ещё раз.');
  }
}

function jobPayload(job){
  try{return typeof job?.payload==='string'?JSON.parse(job.payload):job?.payload||{};}
  catch{return {};}
}

async function pollJob(job){
  try{
    const result=await api('/api/jobs/'+job.id);
    if(state.researchJob!==job)return;
    if(['queued','running'].includes(result.status)){
      state.jobTimer=setTimeout(()=>pollJob(job),2200);
      return;
    }
    if(!await openCard(job.entityId,true))return;
    const payload=jobPayload(result);
    if(payload.budget_blocks?.length)budgetDialog();
    else if(result.status==='failed'||result.status==='interrupted'||(result.status==='partial'&&!payload.sources)){
      toast('Не удалось завершить исследование. Попробуйте ещё раз.');
    }
  }catch(e){
    if(state.researchJob===job){
      stopResearchIndicator();
      toast('Не удалось обновить результаты. Откройте карточку ещё раз.');
    }
  }
}

document.addEventListener('input',e=>{if(e.target.matches('[role="combobox"]')){clearTimeout(search.timer);search.timer=setTimeout(()=>search(e.target),220);}});
document.addEventListener('keydown',e=>{if(e.target.matches('[role="combobox"]')&&e.key==='ArrowDown'){e.preventDefault();e.target.closest('form').querySelector('.search-result')?.focus();}if(e.key==='Escape')document.querySelectorAll('.search-results').forEach(x=>x.hidden=true);});
document.addEventListener('click',async event=>{
  const source=event.target.closest('a[data-source]');if(source)track('source_opened',source.hostname);
  const el=event.target.closest('[data-action]');if(!el)return;event.preventDefault();
  try{
    const a=el.dataset.action;
    if(a==='home')await home();if(a==='sources')await sources();if(a==='recent')await recent();
    if(a==='open')await openCard(el.dataset.id);
    if(a==='draft'){el.disabled=true;try{await researchNewBrand(el.dataset.name);}finally{el.disabled=false;}}
    if(a==='tab'){state.tab=el.dataset.tab;track('tab_opened',state.tab);renderCard();}
    if(a==='format'){state.format=el.dataset.format;renderPlacements();}
    if(a==='preset'){state.start=202601;state.end=202609;track('period_changed','202601-202609');await openCard(state.card.entity.id,true);}
    if(a==='feedback')feedback();if(a==='close-modal')$('#modal').close();
    if(a==='add-fact')addFact(el.dataset.kind||'website');if(a==='research')researchDialog();
    if(a==='start-research'){el.disabled=true;try{await startResearch(state.card.entity.id);}finally{el.disabled=false;}}
    if(a==='review'){await api(`/api/entities/${state.card.entity.id}/facts/${el.dataset.fid}/review`,{status:el.dataset.status});await openCard(state.card.entity.id,true);toast(el.dataset.status==='reviewed'?'Отмечено как проверенное участником':'Запись отклонена и сохранена в истории');}
    if(a==='print')window.print();
    if(a==='add-competitor'){const existing=state.competitors?.candidates.map(x=>x.id)||[];state.manualCompetitors=true;state.selectedCompetitors=[...new Set([...existing,el.dataset.id])].slice(0,10);track('competitors_changed');await renderCompetitors();}
    if(a==='remove-competitor'){state.manualCompetitors=true;state.selectedCompetitors=(state.competitors?.candidates||[]).filter(x=>x.id!==el.dataset.id).map(x=>x.id);await renderCompetitors();}
    if(a==='reset-competitors'){state.manualCompetitors=false;state.selectedCompetitors=[];await renderCompetitors();}
  }catch(e){if(e.budgetBlocked)budgetDialog();else toast(e.message);}
});
document.addEventListener('change',async event=>{
  const field=event.target;
  const form=field.closest('[data-form="competitor-category"]');
  if(!form)return;
  const competitor=form.elements.competitor;
  const button=$('[type=submit]',form);
  if(field===competitor){button.disabled=!competitor.value;return;}
  if(field!==form.elements.category)return;
  const category=field.value;
  button.disabled=true;
  competitor.disabled=true;
  competitor.replaceChildren(new Option('Выберите бренд',''));
  $('.form-error',form).textContent='';
  if(!category)return;
  try{
    const options=await api('/api/competitor-options?category='+encodeURIComponent(category));
    if(!form.isConnected||field.value!==category)return;
    for(const entry of options)competitor.add(new Option(entry.name,entry.id));
    competitor.disabled=!options.length;
  }catch(e){$('.form-error',form).textContent=e.message;}
});

document.addEventListener('submit',async event=>{
  const form=event.target;if(!form.dataset.form)return;event.preventDefault();const values=Object.fromEntries(new FormData(form));const submit=form.querySelector('button[type="submit"]');if(submit)submit.disabled=true;
  try{
    if(['search','competitor-search'].includes(form.dataset.form)){track('search_submitted',values.q);clearTimeout(search.timer);await search(form.querySelector('input'),true);}
    if(form.dataset.form==='competitor-category' && values.competitor){
      state.manualCompetitors=true;
      state.selectedCompetitors=[values.competitor];
      track('competitors_changed');
      await renderCompetitors();
    }
    if(form.dataset.form==='period'){const start=Number(values.start.replace('-','')),end=Number(values.end.replace('-',''));if(start>end)throw new Error('Начало периода должно быть раньше окончания');state.start=start;state.end=end;track('period_changed',`${start}-${end}`);await openCard(state.card.entity.id,true);}
    if(form.dataset.form==='fact'){await api(`/api/entities/${state.card.entity.id}/facts`,values);$('#modal').close();await openCard(state.card.entity.id,true);toast('Сведения сохранены со ссылкой на источник');}
    if(form.dataset.form==='feedback'){await api('/api/feedback',{...values,rating:Number(values.rating),entity_id:state.card?.entity.id||null,duration_seconds:Math.min(86400,Math.round((Date.now()-state.taskStarted)/1000))});$('#modal').close();toast('Спасибо, отзыв сохранён');}
  }catch(e){const error=$('.form-error',form);if(error)error.textContent=e.message;else toast(e.message);}finally{if(submit)submit.disabled=form.dataset.form==='competitor-category'&&!form.elements.competitor.value;}
});

async function boot(){try{state.meta=await api('/api/meta');
  if(!sessionStorage.getItem('infosales-session')){track('session_started');sessionStorage.setItem('infosales-session','1');}
  const params=new URLSearchParams(location.search);if(params.get('entity')){const start=Number(params.get('start')),end=Number(params.get('end'));if(start&&end){state.start=start;state.end=end;}await openCard(params.get('entity'));}else await home();
}catch(e){main.innerHTML=empty('Не удалось открыть пространство',e.message,`<a class="button" href="/">Повторить</a>`);}}
boot();
