"""Sarco Workspace su PC · Personale (proposta A scelta da Giulia il 04/12/2026).

Elenco dei dipendenti a sinistra, scheda a destra con le linguette Dati, Competenze, Turni, Inadempienze, Documenti.
Le inadempienze sono di ogni tipo (Giulia, 04/12/2026): presenze, comunicazioni, pulizie, manutenzione, produzione,
analisi, altro. Le pulizie entrano da sole dall'app; le altre le registra l'ufficio con «Registra inadempienza».
Con «Registro inadempienze» si vedono quelle di tutti, e si scaricano in Excel.
"""

from collections import Counter
from datetime import date, timedelta
from io import BytesIO

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .models import Dipendente, Inadempienza, Postazione, Turno
from .views_pc import menu_pc, solo_ufficio

C = Inadempienza.Categoria
T = Inadempienza.Tipo

# periodo scelto: giorni indietro da oggi
PERIODI = {'30': ('Ultimi 30 giorni', 30), '90': ('Ultimi 90 giorni', 90), '365': ('Ultimo anno', 365)}
# oltre questa quantità di inadempienze negli ultimi 90 giorni la persona è «oltre soglia»
SOGLIA_90_GIORNI = 5
# colore di ogni categoria (classe CSS)
COLORI = {C.PRESENZE: 'pres', C.COMUNICAZIONI: 'com', C.PULIZIE: 'pul', C.MANUTENZIONE: 'man',
          C.PRODUZIONE: 'prod', C.ANALISI: 'ana', C.ALTRO: 'altro'}
PROVVEDIMENTI = ['Colloquio', 'Richiamo verbale', 'Richiamo scritto', 'Contestazione disciplinare', 'Altro']
SCHEDE = [('dati', 'Dati'), ('competenze', 'Competenze'), ('turni', 'Turni'), ('inadempienze', 'Inadempienze'),
          ('documenti', 'Documenti')]
# nomi brevi dei tipi, per il riepilogo nei riquadri
BREVI = {T.RITARDO: ('ritardo', 'ritardi'), T.USCITA_ANTICIPATA: ('uscita ant.', 'uscite ant.'),
         T.ASSENZA: ('assenza', 'assenze'), T.MANCATA_COMUNICAZIONE: ('mancata', 'mancate'),
         T.PULIZIA_PARZIALE: ('parz.', 'parz.'), T.PULIZIA_NON_IDONEA: ('non id.', 'non id.'),
         T.PULIZIA_NON_ESEGUITA: ('non es.', 'non es.'), T.GUASTO_NON_SEGNALATO: ('guasto', 'guasti'),
         T.CONTROLLO_SALTATO: ('controllo', 'controlli'), T.FERMO_NON_REGISTRATO: ('fermo', 'fermi'),
         T.ERRORE_PRODUZIONE: ('errore', 'errori'), T.ANALISI_NON_ESEGUITA: ('analisi', 'analisi'),
         T.ALTRO: ('altro', 'altri')}


def _periodo(request):
    chiave = request.GET.get('periodo') if request.GET.get('periodo') in PERIODI else '90'
    return chiave, timezone.localdate() - timedelta(days=PERIODI[chiave][1])


def _sottotitolo(dip):
    """«OdL · Imp 1»: ruolo e posto dell'ultimo turno lavorato (dal file turni)."""
    t = (dip.turni.filter(data__lte=timezone.localdate()).exclude(postazione='').order_by('-data').first()
         or dip.turni.exclude(postazione='').order_by('data').first())
    parti = [dip.qualifica or (t.ruolo if t and t.ruolo else '') or dip.mansioni_display]
    if t:
        parti.append(t.get_postazione_display())
    return ' · '.join(p for p in parti if p)


def _iniziali(dip):
    pezzi = dip.nome.split()
    return ''.join(p[0] for p in pezzi[:2]).upper() or '?'


def _scelte_tipo():
    """Le voci del menu «Che cosa»: per ogni categoria i suoi tipi più «Altro». Valore = CATEGORIA:TIPO."""
    return [(c.label, [(f'{c.value}:{t.value}', t.label) for t in Inadempienza.TIPI_DI[c]]
             + [(f'{c.value}:{T.ALTRO}', 'Altro (scrivilo nella nota)')]) for c in C]


def _foto_segnate(i):
    """Le foto segnate dal responsabile piazzale su una pulizia convalidata in parte: [(url, nota)]."""
    if not i.pulizia_id:
        return []
    from .pulizie import foto_di

    url = {k: u for k, u, _ in foto_di(i.pulizia)}
    out = []
    for f in i.foto_segnate.all():
        k = f'a{f.allegato_id}' if f.allegato_id else f.quale
        if k in url:
            out.append((url[k], f.nota))
    return out


def _voce(i):
    titolo = i.get_tipo_display()
    if i.pulizia_id:
        titolo = f'{titolo} · {i.pulizia.titolo}'
    chi = ''
    if i.segnalata_da_id:
        d = getattr(i.segnalata_da, 'dipendente', None)
        chi = d.nome_breve if d else (i.segnalata_da.get_full_name() or i.segnalata_da.username)
    return {'i': i, 'titolo': titolo, 'colore': COLORI.get(i.categoria, 'altro'), 'categoria': i.get_categoria_display(),
            'chi': chi or ('app' if i.pulizia_id else ''), 'foto': _foto_segnate(i)}


def _riepilogo(qs):
    """Un riquadro per categoria: quante e di che tipo."""
    per_tipo = Counter(qs.values_list('tipo', flat=True))
    per_cat = Counter(qs.values_list('categoria', flat=True))
    out = []
    for c in C:
        tipi = Inadempienza.TIPI_DI[c] + [T.ALTRO]
        dettaglio = []
        for t in tipi:
            n = qs.filter(categoria=c, tipo=t).count() if t == T.ALTRO else per_tipo.get(t, 0)
            if n:
                uno, piu = BREVI[t]
                dettaglio.append(f'{n} {uno if n == 1 else piu}')
        out.append({'chiave': c.value, 'nome': c.label, 'n': per_cat.get(c.value, 0), 'colore': COLORI[c],
                    'dettaglio': ' · '.join(dettaglio) or 'nessuna'})
    return out


def _conteggi(dal):
    """pk dipendente → inadempienze dal giorno dato."""
    return dict(Inadempienza.objects.filter(data__gte=dal).values_list('dipendente').annotate(n=Count('pk')))


def _contesto_base(request, **extra):
    contesto = {'titolo_pagina': 'Personale', 'periodi': [(k, v[0]) for k, v in PERIODI.items()]}
    contesto.update(menu_pc(request))
    contesto.update(extra)
    return contesto


@solo_ufficio
def personale(request):
    oggi = timezone.localdate()
    periodo, dal = _periodo(request)
    q = (request.GET.get('q') or '').strip()
    tutti = list(Dipendente.objects.filter(attivo=True).order_by('nome'))
    conti = _conteggi(dal)
    conti_90 = _conteggi(oggi - timedelta(days=90))
    elenco = [{'d': d, 'sotto': _sottotitolo(d), 'n': conti.get(d.pk, 0), 'oltre': conti_90.get(d.pk, 0) >= SOGLIA_90_GIORNI}
              for d in tutti if not q or q.lower() in d.nome.lower()]

    pk = request.GET.get('dip') or ''
    dip = next((d for d in tutti if str(d.pk) == pk), None) or (elenco[0]['d'] if elenco else None)
    scheda = request.GET.get('scheda') if request.GET.get('scheda') in dict(SCHEDE) else 'inadempienze'
    contesto = _contesto_base(request, elenco=elenco, q=q, dip=dip, scheda=scheda, schede=SCHEDE, periodo=periodo,
                              periodo_nome=PERIODI[periodo][0], vista='dipendenti')
    if dip:
        sue = Inadempienza.objects.filter(dipendente=dip, data__gte=dal)
        cat = request.GET.get('cat') if request.GET.get('cat') in C.values else ''
        voci = sue.filter(categoria=cat) if cat else sue
        voci = voci.select_related('pulizia', 'segnalata_da__dipendente').prefetch_related('foto_segnate')
        contesto.update({
            'sotto': _sottotitolo(dip), 'iniziali': _iniziali(dip), 'n_periodo': sue.count(),
            'oltre': conti_90.get(dip.pk, 0) >= SOGLIA_90_GIORNI, 'soglia': SOGLIA_90_GIORNI,
            'riepilogo': _riepilogo(sue), 'cat': cat, 'cat_nome': C(cat).label if cat else '',
            'voci': [_voce(i) for i in voci[:100]],
            'senza_provvedimento': list(Inadempienza.objects.filter(dipendente=dip, provvedimento='').order_by('-data', '-pk')[:50]),
            'scelte_tipo': _scelte_tipo(), 'provvedimenti': PROVVEDIMENTI, 'oggi_iso': oggi.isoformat(),
        })
        if scheda == 'dati':
            from .views_ufficio import scheda_anagrafica
            contesto['s'] = scheda_anagrafica(dip)
        elif scheda == 'competenze':
            contesto['competenze'] = _competenze(dip)
        elif scheda == 'turni':
            contesto['turni_vicini'] = list(dip.turni.filter(data__range=(oggi - timedelta(days=7), oggi + timedelta(days=14)))
                                            .order_by('data'))
            contesto['oggi'] = oggi
        elif scheda == 'documenti':
            from .views_hr import documenti_per
            documenti = list(documenti_per(dip).order_by('-caricato_il')[:50])
            letti = set(dip.prese_visione.values_list('documento_id', flat=True)) if hasattr(dip, 'prese_visione') else set()
            contesto['documenti'] = [{'doc': d, 'letto': d.pk in letti} for d in documenti]
    return render(request, 'turni/pc/personale.html', contesto)


def _competenze(dip):
    oggi = timezone.localdate()
    postazioni = Counter(dip.turni.filter(data__range=(oggi - timedelta(days=180), oggi)).exclude(postazione='')
                         .values_list('postazione', flat=True))
    nomi = dict(Postazione.choices)
    incarichi = [n for campo, n in (('resp_piazzale', 'Responsabile piazzale'), ('resp_impianto', 'Responsabile impianto'),
                                    ('resp_manutenzione', 'Responsabile manutenzione'), ('resp_logistica', 'Responsabile logistica'),
                                    ('acquisti', 'Ordina i ricambi')) if getattr(dip, campo)]
    return {'mansioni': dip.mansioni_display, 'qualifica': dip.qualifica, 'ruolo_app': dip.get_ruolo_app_display(),
            'mo': dip.get_livello_mo_display() if dip.livello_mo else '', 'incarichi': incarichi,
            'postazioni': [(nomi.get(p, p), n) for p, n in postazioni.most_common()]}


def _torna(dip, scheda='inadempienze'):
    return redirect(f'{reverse("turni:pc_personale")}?dip={dip.pk}&scheda={scheda}')


@solo_ufficio
def registra_inadempienza(request, pk):
    dip = get_object_or_404(Dipendente, pk=pk)
    if request.method != 'POST':
        return _torna(dip)
    cat, _, tipo = (request.POST.get('che_cosa') or '').partition(':')
    nota = (request.POST.get('nota') or '').strip()[:300]
    try:
        quando = date.fromisoformat(request.POST.get('data') or '')
    except ValueError:
        quando = None
    valido = cat in C.values and (tipo == T.ALTRO or tipo in Inadempienza.TIPI_DI[C(cat)])
    if not valido or not quando or quando > timezone.localdate():
        messages.error(request, 'Scegli che cosa è successo e una data che non sia nel futuro.')
    elif tipo == T.ALTRO and not nota:
        messages.error(request, 'Con «Altro» scrivi nella nota che cosa è successo.')
    else:
        Inadempienza.objects.create(dipendente=dip, data=quando, categoria=cat, tipo=tipo, nota=nota,
                                    segnalata_da=request.user)
        messages.success(request, f'Inadempienza registrata per {dip.nome_breve}.')
    return _torna(dip)


@solo_ufficio
def registra_provvedimento(request, pk):
    dip = get_object_or_404(Dipendente, pk=pk)
    if request.method != 'POST':
        return _torna(dip)
    scelte = Inadempienza.objects.filter(dipendente=dip, pk__in=request.POST.getlist('inadempienza'))
    cosa = request.POST.get('provvedimento')
    nota = (request.POST.get('nota') or '').strip()
    if not scelte or cosa not in PROVVEDIMENTI:
        messages.error(request, 'Scegli almeno un\'inadempienza e il provvedimento.')
    elif cosa == 'Altro' and not nota:
        messages.error(request, 'Con «Altro» scrivi nella nota quale provvedimento.')
    else:
        testo = (f'{cosa} · {nota}' if nota else cosa)[:120]
        n = scelte.update(provvedimento=testo, provvedimento_il=timezone.localdate(), provvedimento_da=request.user)
        messages.success(request, f'Provvedimento registrato su {n} inadempienz{"a" if n == 1 else "e"}.')
    return _torna(dip)


def _registro_qs(request):
    periodo, dal = _periodo(request)
    qs = Inadempienza.objects.filter(data__gte=dal).select_related('dipendente', 'pulizia', 'segnalata_da__dipendente')
    cat = request.GET.get('cat') if request.GET.get('cat') in C.values else ''
    if cat:
        qs = qs.filter(categoria=cat)
    dip = request.GET.get('dip') or ''
    if dip.isdigit():
        qs = qs.filter(dipendente_id=dip)
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(dipendente__nome__icontains=q) | Q(nota__icontains=q))
    return qs, periodo, cat, q


@solo_ufficio
def registro(request):
    qs, periodo, cat, q = _registro_qs(request)
    contesto = _contesto_base(request, vista='registro', periodo=periodo, cat=cat, q=q,
                              riepilogo=_riepilogo(qs),
                              voci=[_voce(i) for i in qs.prefetch_related('foto_segnate')[:300]], totale=qs.count(),
                              categorie=[(c.value, c.label) for c in C],
                              excel=reverse('turni:pc_personale_excel') + '?' + request.GET.urlencode())
    return render(request, 'turni/pc/personale_registro.html', contesto)


@solo_ufficio
def registro_excel(request):
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    qs, periodo, _, _ = _registro_qs(request)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Inadempienze'
    testa = ['Data', 'Dipendente', 'Categoria', 'Tipo', 'Pulizia', 'Nota', 'Segnalata da', 'Provvedimento', 'Provvedimento il']
    ws.append(testa)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='00384F')
    for i in qs.order_by('-data', 'dipendente__nome'):
        v = _voce(i)
        ws.append([i.data, i.dipendente.nome_breve, i.get_categoria_display(), i.get_tipo_display(),
                   i.pulizia.titolo if i.pulizia_id else '', i.nota, v['chi'], i.provvedimento, i.provvedimento_il])
    for riga in ws.iter_rows(min_row=2):
        for c in (riga[0], riga[8]):
            c.number_format = 'DD/MM/YYYY'
    for col, larg in zip('ABCDEFGHI', (12, 24, 16, 30, 30, 50, 20, 34, 16)):
        ws.column_dimensions[col].width = larg
    ws.freeze_panes = 'A2'
    buf = BytesIO()
    wb.save(buf)
    nome = f'Inadempienze {timezone.localdate():%Y-%m-%d}'
    risposta = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    risposta['Content-Disposition'] = f'attachment; filename="{nome}.xlsx"'
    return risposta
