"""Trasporti su PC, step 1 sul modello DOT (richiesta #58, Giulia 02/12/2026): le anagrafiche.

Ogni pagina ha l'elenco a sinistra (ricerca e filtri con i conteggi) e la scheda a destra, come in DOT.
Disegno approvato da Giulia sulla tela «Dashboard Sarco» (Step 1 · Driver, Mezzi, Clienti, Luoghi).
"""

from django import forms
import calendar
from datetime import datetime, timedelta

from django.contrib import messages
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import trasporti as tr
from . import logistica as lg
from .models import (MEZZI_DI_CARICO, GIORNI_SETTIMANA, AutistaEsterno, Carico, ClienteTrasporti, ImpostazioniLogistica, Dipendente, EccezioneProdotto, LuogoTrasporti,
                     BozzaProgramma, EventoMezzo, MezzoTrasporto, MovimentoSemirimorchio, NotaLuogo, Notifica, Omologa, Prodotto, Servizio, Vettore)
from .views_pc import menu_pc, solo_ufficio

# le schede di Trasporti, come il menu di DOT: quelle senza pagina arrivano con i prossimi step
SCHEDE = [('Dashboard', 'turni:tr_dashboard'), ('Carichi', 'turni:tr_carichi'), ('Pianificazione', 'turni:tr_pianificazione'), ('Servizi', 'turni:tr_servizi'), ('Driver', 'turni:tr_driver'),
          ('Mezzi', 'turni:tr_mezzi'), ('Vettori', 'turni:tr_vettori'), ('Clienti', 'turni:tr_clienti'), ('Luoghi', 'turni:tr_luoghi'),
          ('Prodotti', 'turni:tr_prodotti')]


def _schede(attiva):
    return [{'nome': n, 'url': reverse(u) if u else None, 'attiva': n == attiva} for n, u in SCHEDE]


def _tono_giorni(giorni):
    if giorni < 0:
        return 'rosso'
    if giorni == 0:
        return 'rosso'
    return 'arancio' if giorni <= 30 else 'verde'


def _quando(data, giorni):
    if giorni == 0:
        return 'oggi'
    if giorni < 0:
        return f'scaduta il {data:%d/%m/%Y}'
    if giorni <= 30:
        return f'{data:%d/%m}'
    return f'{data:%d/%m/%Y}'


def _pagina(request, attiva, contesto):
    contesto.update({'titolo_pagina': f'Trasporti · {attiva}', 'schede': _schede(attiva), 'q': request.GET.get('q', '')})
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti.html', contesto)


def _filtri(request, voci, attivo):
    """Le pillole dei filtri: [(chiave, nome, quanti)] → link che tengono la ricerca."""
    q = request.GET.get('q', '')
    return [{'nome': f'{n} {c}', 'url': '?' + '&'.join(p for p in (f'f={k}' if k else '', f'q={q}' if q else '') if p), 'attivo': k == attivo}
            for k, n, c in voci]


# ---------------------------------------------------------------- Driver

@solo_ufficio
def driver(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    dipendenti = list(tr.autisti_dipendenti())
    esterni = list(AutistaEsterno.objects.filter(attivo=True))
    if q:
        dipendenti = [d for d in dipendenti if q.lower() in d.nome.lower()]
        esterni = [e for e in esterni if q.lower() in f'{e.nome} {e.ditta}'.lower()]
    oggi = timezone.localdate()
    elenco = []
    if f != 'esterni':
        for d in dipendenti:
            vis = tr.idoneita(d)
            pill = [('In turno oggi', 'verde') if tr.in_turno_oggi(d, oggi) else ('Non in turno oggi', 'grigio')]
            if vis is None:
                pill.append(('Idoneità da inserire', 'arancio'))
            elif vis.giorni < 0:
                pill.append((f'Idoneità scaduta {vis.scade_il:%d/%m}', 'rosso'))
            elif vis.giorni <= 30:
                pill.append((f'Idoneità {vis.scade_il:%d/%m}', 'arancio'))
            elenco.append({'titolo': d.nome_breve, 'sotto': 'Dipendente · autista', 'pill': pill, 'url': f'?d={d.pk}', 'scelto': request.GET.get('d') == str(d.pk)})
    if f != 'dipendenti':
        for e in esterni:
            elenco.append({'titolo': e.nome, 'sotto': f'Esterno{" · " + e.ditta if e.ditta else ""}',
                           'pill': [('Esterno', 'grigio')] + ([('Esempio', 'arancio')] if e.esempio else []),
                           'url': f'?e={e.pk}', 'scelto': request.GET.get('e') == str(e.pk)})

    scheda = None
    if request.GET.get('d'):
        d = get_object_or_404(Dipendente, pk=request.GET['d'])
        vis = tr.idoneita(d)
        giorni = tr.turni_settimana(d, oggi)
        campi = [('Turni questa settimana', ', '.join(giorni) + ' (file turni)' if giorni else 'nessuno nell\'area Trasporti'),
                 ('Sa fare anche', d.mansioni_display or '—'),
                 ('Mezzo abituale', 'arriva con la Pianificazione (step 2)'),
                 ('Ore di guida oggi', 'arrivano con l\'app dell\'autista (step 5)'),
                 ('Idoneità alla mansione', (f'{"scaduta il " if vis.giorni < 0 else ""}{vis.scade_il:%d/%m/%Y}' if vis else 'da inserire'))]
        avviso = None
        if vis and vis.giorni < 0:
            avviso = ('Idoneità scaduta: avvisa chi segue il personale', 'rosso')
        scheda = {'titolo': d.nome_breve, 'sotto': 'Dipendente · autista', 'badge': elenco_badge(elenco, f'?d={d.pk}'),
                  'campi': campi, 'avviso': avviso,
                  'nota': 'I dipendenti arrivano dal file turni: si cambiano lì, non qui.', 'tasti': []}
    elif request.GET.get('e'):
        e = get_object_or_404(AutistaEsterno, pk=request.GET['e'])
        scheda = {'titolo': e.nome, 'sotto': f'Autista esterno{" · " + e.ditta if e.ditta else ""}', 'badge': ('Esterno', 'grigio'),
                  'campi': [('Ditta', e.ditta or 'da definire'), ('Telefono', e.telefono or 'da definire'), ('Email', e.email or 'da definire'),
                            ('Il programma gli arriva', f'con un messaggio pronto · {e.get_canale_display()}'), ('Targa abituale', e.targa_abituale or 'da definire'),
                            ('Conferma del carico', 'dall\'app, con lo step 5 (richiesta #57)'), ('Note', e.note or '—')],
                  'avviso': ('Dato d\'esempio: sparisce quando carichi i dati veri', 'arancio') if e.esempio else None,
                  'tasti': [('Modifica', reverse('turni:tr_modifica', args=['esterno', e.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · autisti dal file turni ed esterni',
        'nuovo': ('+ Nuovo autista esterno', reverse('turni:tr_nuovo', args=['esterno'])),
        'cerca': 'Cerca autista',
        'filtri': _filtri(request, [('', 'Tutti', len(dipendenti) + len(esterni)), ('dipendenti', 'Dipendenti', len(dipendenti)), ('esterni', 'Esterni', len(esterni))], f),
        'elenco': elenco, 'scheda': scheda,
        'piede': 'I dipendenti arrivano dal file turni (mansione Autista o turni nell\'area Trasporti): non si inseriscono a mano.',
        'vuoto': 'Nessun autista trovato.',
    }
    return _pagina(request, 'Driver', contesto)


def elenco_badge(elenco, url):
    voce = next((v for v in elenco if v['url'] == url), None)
    return voce['pill'][0] if voce else None


# ---------------------------------------------------------------- Mezzi

def _pill_mezzo(m):
    s = m.prossima_scadenza()
    pill = []
    if s:
        nome, data, giorni = s
        pill.append((f'{nome} {_quando(data, giorni)}', _tono_giorni(giorni)))
    else:
        pill.append(('Scadenze da inserire', 'grigio'))
    if not m.attivo:
        pill.append(('Non in uso', 'grigio'))
    danni = lg.danni_aperti(m)  # Logistica step 6 (#78)
    if danni:
        pill.insert(0, ('Fermo · danno', 'rosso') if any(e.utilizzabile is False for e in danni) else ('Danno aperto', 'arancio'))
    return pill


@solo_ufficio
def mezzi(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    tutti = MezzoTrasporto.objects.all()
    if q:
        tutti = tutti.filter(Q(targa__icontains=q) | Q(modello__icontains=q) | Q(marca__icontains=q))
    voci = [('', 'Tutti', tutti.count())] + [(k, n, tutti.filter(tipo=k).count()) for k, n in MezzoTrasporto.Tipo.choices if tutti.filter(tipo=k).exists()]
    scelti = tutti.filter(tipo=f) if f else tutti
    scelti = sorted(scelti, key=lambda m: (not m.attivo, m.prossima_scadenza()[1] if m.prossima_scadenza() else timezone.localdate().replace(year=9999)))
    elenco = [{'titolo': m.targa, 'sotto': ' · '.join(x for x in (m.get_tipo_display(), m.marca, m.modello) if x), 'pill': _pill_mezzo(m),
               'url': f'?id={m.pk}' + (f'&f={f}' if f else ''), 'scelto': request.GET.get('id') == str(m.pk)} for m in scelti]
    scheda = None
    if request.GET.get('id'):
        m = get_object_or_404(MezzoTrasporto, pk=request.GET['id'])
        oggi = timezone.localdate()

        def data(d):
            return f'{d:%d/%m/%Y}' + (' · oggi' if d == oggi else ' · scaduta' if d < oggi else '') if d else 'da inserire'

        avviso = None
        s = m.prossima_scadenza()
        if s and s[2] <= 0:
            avviso = ((f'{s[0]} scaduta: non si può pianificare finché non è a posto' if s[2] < 0
                       else f'{s[0]} in scadenza oggi: da domani non si potrà pianificare finché non è a posto'), 'rosso')
        scheda = {'titolo': m.targa, 'sotto': ' · '.join(x for x in (m.get_tipo_display(), m.marca, m.modello) if x),
                  'badge': _pill_mezzo(m)[0],
                  'campi': [('Tipo', m.get_tipo_display()), ('Cosa carica', m.carica or 'da definire'),
                            ('Portata', f'{m.portata_t:g} t' if m.portata_t is not None else 'da definire'),
                            ('Dove si trova', _dove_mezzo(m)),
                            ('Revisione', data(m.revisione)),
                            ('Assicurazione', data(m.assicurazione) + (f' · {m.compagnia}' if m.compagnia else '')),
                            ('Tassa', data(m.tassa)), ('Note', m.note or '—')]
                  + [('Danno aperto', f"{e.descrizione or e.get_tipo_display()} · {timezone.localtime(e.quando):%d/%m}"
                      + (' · non utilizzabile' if e.utilizzabile is False else ' · si usa lo stesso')) for e in lg.danni_aperti(m)],
                  'avviso': avviso, 'tasti': [('Modifica', reverse('turni:tr_modifica', args=['mezzo', m.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · mezzi dallo scadenziario della Logistica',
        'nuovo': ('+ Nuovo mezzo', reverse('turni:tr_nuovo', args=['mezzo'])),
        'cerca': 'Cerca targa o modello', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': 'In ordine di scadenza: prima quelle più vicine.', 'vuoto': 'Nessun mezzo: carica lo scadenziario da «Importa da Excel».',
    }
    contesto['commuta'] = _commuta_mezzi(True)
    return _pagina(request, 'Mezzi', contesto)


def _commuta_mezzi(elenco):
    return [('Elenco mezzi', reverse('turni:tr_mezzi'), elenco), ('Mezzi nel tempo', reverse('turni:tr_semirimorchi'), not elenco)]


def _dove_mezzo(m):
    gps = 'con il GPS Tracker One (step 6)' + (f' · codice {m.codice_gps}' if m.codice_gps else '')
    if m.tipo != MezzoTrasporto.Tipo.SEMIRIMORCHIO:
        return gps
    st = lg.stato_semirimorchio(m)
    if st['stato'] == 'NUOVO':
        return 'nessun movimento ancora: lo dicono i tasti dell\'autista'
    return f"{st['nome']} · {st['dove']}" + (f" · {st['cosa']}" if st['pieno'] else '')


# ---------------------------------------------------------------- Semirimorchi nel tempo (Logistica step 5, richiesta #77)

@solo_ufficio
def semirimorchi(request):
    """La settimana di ogni semirimorchio Sarco: dove è stato, carico o vuoto, sosta gratuita nei porti e avvisi (alternativa C)."""
    oggi = timezone.localdate()
    lunedi = lg.lunedi_di(_data(request.GET.get('da')) or oggi)
    g = lg.nel_tempo(lunedi)
    sel = request.GET.get('sel', '')
    scelta = next((r for r in g['righe'] if str(r['mezzo'].pk) == sel), None)
    if scelta is None and sel.isdigit():  # un mezzo che questa settimana non ha righe: si apre lo stesso
        m = MezzoTrasporto.objects.filter(pk=sel, attivo=True).first()
        if m is not None:
            scelta = {'mezzo': m, 'stato': lg.stato_semirimorchio(m), 'semirimorchio': m.tipo == MezzoTrasporto.Tipo.SEMIRIMORCHIO, 'celle': [], 'bolli': []}
    if scelta is None and g['righe']:
        scelta = next((r for r in g['righe'] if r['stato']['avvisi']), g['righe'][0])
    base = f'?da={lunedi:%Y-%m-%d}'
    pannello = None
    if scelta:
        m = scelta['mezzo']
        evento = None
        if request.GET.get('ev', '').isdigit():
            evento = EventoMezzo.objects.select_related('autista', 'luogo', 'intervento', 'autore').filter(pk=request.GET['ev'], mezzo=m).first()
        pannello = {'m': m, 'st': scelta['stato'], 'url': reverse('turni:tr_semirimorchio', args=[m.pk]), 'torna': f'{base}&sel={m.pk}',
                    'semirimorchio': scelta['semirimorchio'], 'evento': evento,
                    'successo': lg.dove_successo(evento) if evento is not None and evento.e_danno else None,
                    'url_evento': reverse('turni:tr_evento_mezzo', args=[m.pk]),
                    'url_riparato': reverse('turni:tr_riparato', args=[evento.pk]) if evento is not None and evento.aperto else '',
                    'url_intervento': reverse('turni:intervento', args=[evento.intervento_id]) if evento is not None and evento.intervento_id else '',
                    'eventi': list(m.eventi_mezzo.select_related('autista', 'luogo').order_by('-quando', '-pk')[:6]),
                    'movimenti': list(m.movimenti.select_related('luogo', 'destinazione', 'prodotto', 'autista', 'autore').order_by('-quando', '-pk')[:8]),
                    'ora': f'{timezone.localtime():%Y-%m-%dT%H:%M}', 'modifica': reverse('turni:tr_modifica', args=['mezzo', m.pk])}
    for r in g['righe']:
        r['url'] = f'{base}&sel={r["mezzo"].pk}'
        r['scelta'] = scelta is not None and r['mezzo'].pk == scelta['mezzo'].pk
        for b in r['bolli']:
            b['url'] = f'{base}&sel={r["mezzo"].pk}&ev={b["evento"].pk}'
    danni = [(lg.testo_danno(e), 'rosso' if e.utilizzabile is False else 'arancio', f'{base}&sel={e.mezzo_id}&ev={e.pk}') for e in lg.danni_aperti()]
    contesto = {
        'occhiello': 'Mezzi · semirimorchi, prese in consegna e danni giorno per giorno', 'g': g, 'pannello': pannello,
        'avvisi': danni + [(testo, tono, f'{base}&sel={m.pk}') for (testo, tono), m in g['avvisi']],
        'tipi_evento': [c for c in EventoMezzo.Tipo.choices if c[0] != EventoMezzo.Tipo.RIPARATO],
        'prima': f'?da={lunedi - timedelta(days=7):%Y-%m-%d}', 'dopo': f'?da={lunedi + timedelta(days=7):%Y-%m-%d}',
        'periodo': f'{lunedi:%d/%m} → {lunedi + timedelta(days=8):%d/%m}', 'questa': lunedi == lg.lunedi_di(oggi),
        'commuta': _commuta_mezzi(False), 'azioni': MovimentoSemirimorchio.Azione.choices,
        'luoghi': LuogoTrasporti.objects.filter(attivo=True).order_by('nome'), 'prodotti': Prodotto.objects.filter(attivo=True).order_by('nome'),
        'nuovo': ('+ Nuovo mezzo', reverse('turni:tr_nuovo', args=['mezzo'])),
        'titolo_pagina': 'Trasporti · Mezzi nel tempo', 'schede': _schede('Mezzi'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_semirimorchi.html', contesto)


FOTO_DDT_OK = ('.jpg', '.jpeg', '.png', '.heic', '.pdf')


@solo_ufficio
def semirimorchio(request, pk):
    """L'ufficio segna un movimento a mano (quando l'autista non ha potuto premere il tasto nell'app)."""
    m = get_object_or_404(MezzoTrasporto, pk=pk, tipo=MezzoTrasporto.Tipo.SEMIRIMORCHIO)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?sel={m.pk}'
    if request.method == 'POST':
        azione = request.POST.get('azione', '')
        foto = request.FILES.get('foto_ddt')
        try:
            quando = timezone.make_aware(datetime.strptime(request.POST.get('quando', ''), '%Y-%m-%dT%H:%M'))
        except ValueError:
            quando = timezone.now()

        def luogo(campo):
            v = request.POST.get(campo, '')
            return LuogoTrasporti.objects.filter(pk=v).first() if v.isdigit() else None

        if azione not in MovimentoSemirimorchio.Azione.values:
            messages.error(request, 'Scegli cosa è successo.')
        elif foto and (not foto.name.lower().endswith(FOTO_DDT_OK) or foto.size > 10 * 1024 * 1024):
            messages.error(request, 'La foto del DDT deve essere JPG, PNG, HEIC o PDF, al massimo 10 MB.')
        elif quando > timezone.now() + timedelta(hours=1):
            messages.error(request, 'Il movimento non può essere nel futuro.')
        else:
            prodotto = request.POST.get('prodotto', '')
            lg.registra_movimento(m, azione, quando, luogo('luogo'), ' '.join(request.POST.get('luogo_testo', '').split())[:120],
                                  Prodotto.objects.filter(pk=prodotto).first() if prodotto.isdigit() else None,
                                  _decimale(request.POST.get('quantita_t')), luogo('destinazione'),
                                  ' '.join(request.POST.get('numero_ddt', '').split())[:40], foto, chi=request.user,
                                  note=' '.join(request.POST.get('note', '').split())[:200])
            messages.success(request, f'{m.targa}: «{MovimentoSemirimorchio.Azione(azione).label}» segnato.')
    return redirect(reverse('turni:tr_semirimorchi') + torna)


@solo_ufficio
def evento_mezzo(request, pk):
    """L'ufficio segna una presa in consegna «in ordine», un danno o un incidente (step 6, richiesta #78)."""
    m = get_object_or_404(MezzoTrasporto, pk=pk, attivo=True)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?sel={m.pk}'
    if request.method == 'POST':
        tipo = request.POST.get('tipo', '')
        foto = request.FILES.get('foto')
        descrizione = ' '.join(request.POST.get('descrizione', '').split())[:300]
        luogo = request.POST.get('luogo', '')
        if tipo not in ('IN_ORDINE', 'DANNO', 'INCIDENTE'):
            messages.error(request, 'Scegli cosa segnare.')
        elif tipo != 'IN_ORDINE' and not descrizione:
            messages.error(request, 'Scrivi cosa è danneggiato.')
        elif foto and (not foto.name.lower().endswith(FOTO_DDT_OK) or foto.size > 10 * 1024 * 1024):
            messages.error(request, 'La foto deve essere JPG, PNG, HEIC o PDF, al massimo 10 MB.')
        else:
            e = lg.registra_evento_mezzo(m, tipo, descrizione=descrizione, utilizzabile=request.POST.get('utilizzabile') != 'no',
                                         luogo=LuogoTrasporti.objects.filter(pk=luogo).first() if luogo.isdigit() else None,
                                         foto=foto, chi=request.user)
            testo = f'{m.targa}: «{e.get_tipo_display()}» segnato.'
            if e.e_danno:
                testo += ' Richiesta aperta in Manutenzione.' if e.intervento_id else ' Il mezzo non è collegato a una macchina della Manutenzione: avvisa l\'officina.'
            messages.success(request, testo)
            torna += f'&ev={e.pk}'
    return redirect(reverse('turni:tr_semirimorchi') + torna)


@solo_ufficio
def riparato(request, pk):
    e = get_object_or_404(EventoMezzo, pk=pk)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?sel={e.mezzo_id}'
    if request.method == 'POST' and e.aperto:
        lg.segna_riparato(e, request.user)
        messages.success(request, f'{e.mezzo.targa}: danno chiuso, il mezzo si può di nuovo pianificare.')
    return redirect(reverse('turni:tr_semirimorchi') + torna)


# ---------------------------------------------------------------- Clienti

@solo_ufficio
def clienti(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    tutti = ClienteTrasporti.objects.filter(attivo=True)
    if q:
        tutti = tutti.filter(Q(nome__icontains=q) | Q(cosa__icontains=q))
    voci = [('', 'Tutti', tutti.count())] + [(k, n, tutti.filter(tipo=k).count()) for k, n in ClienteTrasporti.Tipo.choices]
    scelti = tutti.filter(tipo=f) if f else tutti
    elenco = [{'titolo': c.nome, 'sotto': c.cosa or '—',
               'pill': [(c.get_tipo_display(), 'verde' if c.tipo == 'SARCO' else 'arancio'), (c.get_fatturazione_display() if c.tipo == 'TERZI' else '—', 'grigio')]
               + ([('Esempio', 'grigio')] if c.esempio else []),
               'url': f'?id={c.pk}' + (f'&f={f}' if f else ''), 'scelto': request.GET.get('id') == str(c.pk)} for c in scelti]
    scheda = None
    if request.GET.get('id'):
        c = get_object_or_404(ClienteTrasporti, pk=request.GET['id'])
        scheda = {'titolo': c.nome, 'sotto': 'Lavoro Sarco' if c.tipo == 'SARCO' else 'Cliente conto terzi',
                  'badge': (c.get_tipo_display(), 'verde' if c.tipo == 'SARCO' else 'arancio'),
                  'campi': [('Cosa trasportiamo', c.cosa or 'da definire'), ('Codice rifiuto', c.codice_rifiuto or 'da inserire'),
                            ('Come si fattura', c.get_fatturazione_display()), ('Tariffa', f'{c.tariffa} €' if c.tariffa is not None else 'da inserire'),
                            ('Servizi e pre-fatture', 'arrivano con gli step 2 e 8'), ('Note', c.note or '—')],
                  'avviso': ('Dato d\'esempio: si aggiorna quando carichi i dati veri', 'arancio') if c.esempio else None,
                  'tasti': [('Modifica', reverse('turni:tr_modifica', args=['cliente', c.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · per chi trasportiamo',
        'nuovo': ('+ Nuovo cliente', reverse('turni:tr_nuovo', args=['cliente'])),
        'cerca': 'Cerca cliente', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': '', 'vuoto': 'Nessun cliente.',
    }
    return _pagina(request, 'Clienti', contesto)


# ---------------------------------------------------------------- Luoghi (Logistica step 1: la settimana di ogni luogo)

TONI_LUOGO = {'SEDE': 'verde', 'PIATTAF': 'verde', 'VETRERIA': 'blu', 'IMPIANTO': 'blu', 'DISCARICA': 'grigio', 'PORTO': 'blu',
              'PIAZZALE': 'grigio', 'CARICO': 'verde', 'DEST': 'blu', 'INTERNO': 'grigio'}


def _settimana_scelta(request):
    try:
        g = datetime.strptime(request.GET.get('sett', ''), '%Y-%m-%d').date()
    except ValueError:
        g = timezone.localdate()
    return lg.lunedi_di(g)


@solo_ufficio
def luoghi(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    lunedi = _settimana_scelta(request)
    sett = f'&sett={lunedi:%Y-%m-%d}'
    tutti = LuogoTrasporti.objects.filter(attivo=True).prefetch_related('note_pianificazione')
    if q:
        tutti = tutti.filter(Q(nome__icontains=q) | Q(indirizzo__icontains=q))
    con_avvisi = lg.luoghi_con_avvisi(lunedi)
    voci = ([('', 'Tutti', tutti.count())]
            + [(k, n, tutti.filter(tipo=k).count()) for k, n in LuogoTrasporti.Tipo.choices if tutti.filter(tipo=k).exists()]
            + [('avvisi', 'Con avvisi', tutti.filter(pk__in=con_avvisi).count())])
    scelti = tutti.filter(pk__in=con_avvisi) if f == 'avvisi' else (tutti.filter(tipo=f) if f else tutti)
    scelti = sorted(scelti, key=lambda l: (l.pk not in con_avvisi, l.nome.lower()))  # prima chi ha un avviso nella settimana
    elenco = []
    for l in scelti:
        giorni = lg.settimana(l, lunedi)
        avviso = next((g['nota'] for g in giorni if g['stato'] in ('fermo', 'limitato')), '')
        elenco.append({'titolo': l.nome, 'sotto': l.indirizzo or l.note or '—',
                       'pill': ([('⚠ ' + avviso[:40], 'arancio')] if avviso else []) + [(l.get_tipo_display(), TONI_LUOGO.get(l.tipo, 'grigio'))]
                       + ([('Esempio', 'grigio')] if l.esempio else []),
                       'giorni': giorni[:5], 'url': f'?id={l.pk}' + (f'&f={f}' if f else '') + sett, 'scelto': request.GET.get('id') == str(l.pk)})
    scheda = None
    if request.GET.get('id'):
        l = get_object_or_404(LuogoTrasporti.objects.prefetch_related('note_pianificazione', 'omologhe'), pk=request.GET['id'])
        giorni = lg.settimana(l, lunedi)
        base_url = f'?id={l.pk}' + (f'&f={f}' if f else '')
        avvisi = lg.avvisi(l, lunedi, lunedi + timedelta(days=6))
        apertura = ', '.join(n for k, n in GIORNI_SETTIMANA if k in (l.giorni_apertura or ''))
        posizione = f'{l.latitudine}, {l.longitudine}' if l.latitudine is not None and l.longitudine is not None else 'da inserire'
        scheda = {
            'l': l, 'tono': TONI_LUOGO.get(l.tipo, 'grigio'), 'giorni': giorni,
            'prima': f'{base_url}&sett={lunedi - timedelta(days=7):%Y-%m-%d}', 'dopo': f'{base_url}&sett={lunedi + timedelta(days=7):%Y-%m-%d}',
            'periodo': f'{lunedi.day} → {(lunedi + timedelta(days=6)):%d/%m}', 'questa': lunedi == lg.lunedi_di(timezone.localdate()),
            'avvisi': avvisi, 'note_fisse': [n for n in l.note_pianificazione.all() if n.dal is None],
            'mezzi': lg.mezzi_del_luogo(l), 'come_caricano': l.come_caricano,
            'omologhe': [(o, lg.stato_omologa(o)) for o in l.omologhe.all()],
            'campi': [('Indirizzo', l.indirizzo or 'da inserire'), ('Referente', ' · '.join(x for x in (l.referente, l.telefono) if x) or 'da inserire'),
                      ('Orari', l.orari or 'da inserire'), ('Giorni di lavoro', apertura or 'tutti'), ('Posizione', posizione),
                      ('Zona di arrivo', f'{l.raggio_m} m')] + ([('Sosta gratuita', f'{l.sosta_gratuita_ore} ore dal rilascio')] if l.sosta_gratuita_ore else []),
            'esempio': l.esempio, 'url_note': reverse('turni:tr_luogo_note', args=[l.pk]), 'torna': base_url + sett,
            'modifica': reverse('turni:tr_modifica', args=['luogo', l.pk]),
            'nuova_omologa': f'{reverse("turni:tr_nuovo", args=["omologa"])}?luogo={l.pk}',
            'effetti': NotaLuogo.Effetto.choices, 'oggi': f'{timezone.localdate():%Y-%m-%d}',
        }
    contesto = {
        'occhiello': 'Anagrafiche · dove si carica e si scarica, e quando',
        'nuovo': ('+ Nuovo luogo', reverse('turni:tr_nuovo', args=['luogo'])),
        'cerca': 'Cerca luogo', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'titolo_pagina': 'Trasporti · Luoghi', 'schede': _schede('Luoghi'), 'q': q,
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_luoghi.html', contesto)


@solo_ufficio
def luogo_note(request, pk):
    """Aggiungi una nota fissa o un avviso con le date; togli una nota."""
    l = get_object_or_404(LuogoTrasporti, pk=pk)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?id={l.pk}'
    if request.method == 'POST':
        azione = request.POST.get('azione')
        testo = ' '.join(request.POST.get('testo', '').split())[:300]
        if azione == 'togli':
            NotaLuogo.objects.filter(luogo=l, pk=request.POST.get('nota')).delete()
            messages.success(request, 'Nota tolta.')
        elif azione in ('nota', 'avviso') and not testo:
            messages.error(request, 'Scrivi il testo della nota.')
        elif azione == 'nota':
            NotaLuogo.objects.create(luogo=l, testo=testo, scritta_da=request.user)
            messages.success(request, f'Nota aggiunta a {l}.')
        elif azione == 'avviso':
            try:
                dal = datetime.strptime(request.POST.get('dal', ''), '%Y-%m-%d').date()
                al = datetime.strptime(request.POST.get('al') or request.POST.get('dal', ''), '%Y-%m-%d').date()
            except ValueError:
                messages.error(request, "Scegli il giorno d'inizio dell'avviso.")
                return redirect(reverse('turni:tr_luoghi') + torna + '#avviso')
            if al < dal:
                dal, al = al, dal
            effetto = request.POST.get('effetto')
            effetto = effetto if effetto in NotaLuogo.Effetto.values else NotaLuogo.Effetto.FERMO
            NotaLuogo.objects.create(luogo=l, testo=testo, dal=dal, al=al, effetto=effetto, scritta_da=request.user)
            messages.success(request, f'Avviso aggiunto a {l}: dal {dal:%d/%m} al {al:%d/%m}.')
    return redirect(reverse('turni:tr_luoghi') + torna)



# ---------------------------------------------------------------- Carichi della settimana (Logistica step 2, richiesta #74)
# Alternativa B scelta da Giulia il 04/12/2026: griglia con una riga per luogo e una colonna per giorno, pallini per stato.

TONO_CARICO = {'RICHIESTO': 'richiesto', 'AFFIDATO': 'affidato', 'PARTITO': 'partito', 'ARRIVATO': 'arrivato'}
SEGNO_CARICO = {'RICHIESTO': '?', 'AFFIDATO': '🚚', 'PARTITO': '➜', 'ARRIVATO': '✓'}


def _verso(request):
    v = (request.POST.get('verso') or request.GET.get('v', '')).upper()
    return v if v in Carico.Verso.values else Carico.Verso.ENTRATA


def _decimale(testo):
    from decimal import Decimal, InvalidOperation
    try:
        t = Decimal((testo or '').replace(',', '.').strip())
    except InvalidOperation:
        return None
    return t if 0 <= t < 10000 else None


def _data(testo):
    try:
        return datetime.strptime(testo or '', '%Y-%m-%d').date()
    except ValueError:
        return None


@solo_ufficio
def carichi(request):
    verso, lunedi = _verso(request), _settimana_scelta(request)
    entrata = verso == Carico.Verso.ENTRATA
    base = f'?v={verso}&sett={lunedi:%Y-%m-%d}'
    g = lg.griglia(verso, lunedi)
    sel = request.GET.get('sel', '')
    scelto = None
    if sel.isdigit():
        scelto = Carico.objects.select_related('luogo', 'prodotto', 'vettore', 'autista', 'cliente').filter(pk=sel).first()
    for r in g['righe']:
        for c in r['celle']:
            c['pallini'] = [{'url': f'{base}&sel={x.pk}', 'tono': TONO_CARICO.get(x.stato, ''), 'segno': SEGNO_CARICO.get(x.stato, ''),
                             'scelto': scelto is not None and x.pk == scelto.pk,
                             'titolo': ' · '.join(t for t in (x.nome_stato, x.prodotto.nome if x.prodotto_id else '', x.affidato_a) if t)}
                            for x in c['carichi']]
            c['nuovo'] = f'{base}&luogo={r["luogo"].pk}&giorno={c["giorno"]:%Y-%m-%d}#nuova'
    pannello = None
    if scelto:
        giorno_luogo = lg.giorno_del_luogo(scelto.luogo, scelto.giorno)
        mezzo = lg.mezzo_per(scelto.prodotto, scelto.luogo)
        lun_sc = lg.lunedi_di(scelto.giorno)
        pannello = {
            'c': scelto, 'giorno': lg.nome_giorno(scelto.giorno), 'tonnellate': lg.tonnellate(scelto),
            'arrivo': lg.nome_giorno(lg.arrivo(scelto)) if scelto.verso == Carico.Verso.ENTRATA and lg.arrivo(scelto) != scelto.giorno else '',
            'avviso': giorno_luogo if giorno_luogo['stato'] != 'aperto' else None,
            'mezzo': (lg.NOME_MEZZO.get(mezzo[0], mezzo[0]), mezzo[1]) if mezzo else None,
            'eventi': scelto.eventi.select_related('autore')[:12], 'url': reverse('turni:tr_carico', args=[scelto.pk]),
            'torna': f'{base}&sel={scelto.pk}', 'chiudi': base, 'giorno_iso': f'{scelto.giorno:%Y-%m-%d}',
            'vettori': Vettore.objects.filter(attivo=True), 'autisti': tr.autisti_dipendenti(),
            'giorni': [(f'{lun_sc + timedelta(days=i):%Y-%m-%d}', lg.nome_giorno(lun_sc + timedelta(days=i))) for i in range(7)],
            'annullato': scelto.stato == Carico.Stato.ANNULLATO, 'oggi': f'{timezone.localdate():%Y-%m-%d}',
        }
        if scelto.stato == Carico.Stato.PARTITO and scelto.partito_il and scelto.partito_il < timezone.localdate():
            giorni = (timezone.localdate() - scelto.partito_il).days
            testo = lg.sollecito(scelto)
            pannello['sollecito'] = {'testo': testo, 'giorni': giorni,
                                     'whatsapp': tr.link_whatsapp(scelto.vettore.telefono if scelto.vettore_id else '', testo)}
    da_affidare = [] if scelto else list(lg.carichi_settimana(verso, lunedi).filter(stato=Carico.Stato.RICHIESTO)[:8])
    aspettare = None
    pieni = g['arrivi']['pieni'] if g['arrivi'] else []
    if pieni and not scelto:
        giorno_pieno = _data(request.GET.get('pieno'))
        cella = next((c for c in pieni if c['giorno'] == giorno_pieno), pieni[0])
        aspettare = lg.chi_puo_aspettare(cella['giorno'])
        aspettare.update({'t': cella['t'], 'oltre': cella['oltre'], 'nome': f'{lg.NOMI_LUNGHI[cella["giorno"].weekday()].capitalize()} {cella["giorno"].day}',
                          'nome_dopo': f'{lg.NOMI_LUNGHI[aspettare["dopo"].weekday()]} {aspettare["dopo"].day}',
                          'url': reverse('turni:tr_carichi_rinvia'), 'torna': f'{base}&pieno={cella["giorno"]:%Y-%m-%d}',
                          'giorno_iso': f'{cella["giorno"]:%Y-%m-%d}', 'basta': sum((v['t'] for v in aspettare['voci']), 0) >= cella['oltre']})
        for i, v in enumerate(aspettare['voci']):
            v['id'] = f'msg-{i}'
            v['whatsapp'] = tr.link_whatsapp(v['vettore'].telefono, v['messaggio'])
    for c in pieni:
        c['url'] = f'{base}&pieno={c["giorno"]:%Y-%m-%d}'
        c['nome'] = f'{lg.NOMI_LUNGHI[c["giorno"].weekday()].capitalize()} {c["giorno"].day}'
    for x in da_affidare:
        x.url = f'{base}&sel={x.pk}'
        x.nome_giorno = lg.nome_giorno(x.giorno)
    n = g['numeri']
    numeri = [(n['richiesti'], 'consegne in settimana', 'blu'), (n['arrivati'], 'consegnate', 'verde'),
              (n['senza_conferma'], 'partiti senza conferma di scarico', 'rosso' if n['senza_conferma'] else 'verde'),
              (n['indietro'], _plurale(n['indietro'], 'cliente indietro', 'clienti indietro').split(' ', 1)[1], 'rosso' if n['indietro'] else 'verde')] if not entrata else [
              (n['richiesti'], 'carichi richiesti', 'blu'),
              (n['affidati'], f'affidati · {n["da_affidare"]} da affidare' if n['da_affidare'] else 'affidati · tutti', 'affidato'),
              (n['arrivati'], 'ricevuti' if entrata else 'consegnati', 'verde'),
              (f'~{g["arrivi"]["totale"]:.0f} t', 'arrivano in piazzale', 'arancio') if entrata else (f'~{g["totale_t"]:.0f} t', 'previste in uscita', 'arancio')]
    oggi = timezone.localdate()
    nuova = {
        'luogo': int(request.GET['luogo']) if request.GET.get('luogo', '').isdigit() else None, 'giorno': request.GET.get('giorno') or f'{max(oggi, lunedi):%Y-%m-%d}',
        'luoghi': LuogoTrasporti.objects.filter(attivo=True).order_by('nome'),
        # prima i rifiuti in entrata (o i prodotti in uscita), poi il resto
        'prodotti': sorted(Prodotto.objects.filter(attivo=True).filter(natura__in=['IN', 'GIRO', 'SCARTO'] if entrata else ['MPS', 'TERZI', 'GIRO', 'SCARTO']),
                           key=lambda p: (p.natura not in (('IN',) if entrata else ('MPS', 'TERZI')), p.nome.lower())),
        'clienti': ClienteTrasporti.objects.filter(attivo=True).order_by('nome'),
    }
    ultimo = 4 if len(g['giorni']) == 5 else 6
    contesto = {
        'occhiello': 'Logistica · carichi della settimana', 'nuovo': ('+ Nuova richiesta', f'{base}#nuova'),
        'verso': verso, 'entrata': entrata, 'g': g, 'numeri': numeri, 'pannello': pannello, 'da_affidare': da_affidare, 'base': base,
        'aspettare': aspettare, 'pieni': pieni, 'url_soglia': reverse('turni:tr_carichi_soglia'),
        'url_ddt': reverse('turni:tr_carichi_ddt'), 'vettori': Vettore.objects.filter(attivo=True),
        'nomi_giorni': [lg.nome_giorno(x) for x in g['giorni']], 'nuova': nuova, 'url_nuova': reverse('turni:tr_carichi_nuovo'),
        'v_entrata': f'?v=IN&sett={lunedi:%Y-%m-%d}', 'v_uscita': f'?v=OUT&sett={lunedi:%Y-%m-%d}',
        'prima': f'?v={verso}&sett={lunedi - timedelta(days=7):%Y-%m-%d}', 'dopo': f'?v={verso}&sett={lunedi + timedelta(days=7):%Y-%m-%d}',
        'periodo': f'{lunedi.day} → {(lunedi + timedelta(days=ultimo)):%d/%m}', 'questa': lunedi == lg.lunedi_di(oggi),
        'titolo_pagina': 'Trasporti · Carichi', 'schede': _schede('Carichi'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_carichi.html', contesto)


@solo_ufficio
def carichi_nuovo(request):
    verso = _verso(request)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?v={verso}'
    if request.method != 'POST':
        return redirect(reverse('turni:tr_carichi') + torna)
    giorno = _data(request.POST.get('giorno'))
    luogo = LuogoTrasporti.objects.filter(pk=request.POST.get('luogo') or 0).first() if (request.POST.get('luogo') or '').isdigit() else None
    if luogo is None or giorno is None:
        messages.error(request, 'Scegli il luogo e il giorno del carico.')
        return redirect(reverse('turni:tr_carichi') + torna + '#nuova')
    prodotto = Prodotto.objects.filter(pk=request.POST['prodotto']).first() if request.POST.get('prodotto', '').isdigit() else None
    cliente = ClienteTrasporti.objects.filter(pk=request.POST['cliente']).first() if request.POST.get('cliente', '').isdigit() else None
    quanti = request.POST.get('quanti', '1')
    quanti = int(quanti) if quanti.isdigit() else 1
    nuovi = lg.richiedi(verso, luogo, giorno, quanti, prodotto, _decimale(request.POST.get('quantita_t')), cliente,
                        ' '.join(request.POST.get('note', '').split())[:300], request.user)
    messages.success(request, f'{_plurale(len(nuovi), "carico richiesto", "carichi richiesti")} per {lg.nome_giorno(giorno)} · {luogo}.')
    stato = lg.giorno_del_luogo(luogo, giorno)
    if stato['stato'] in ('fermo', 'chiuso'):
        messages.warning(request, f'Attenzione: {lg.nome_giorno(giorno)} {luogo} è {stato["testo"]}' + (f' ({stato["nota"]})' if stato['nota'] else '') + '.')
    return redirect(reverse('turni:tr_carichi') + f'?v={verso}&sett={lg.lunedi_di(giorno):%Y-%m-%d}&sel={nuovi[0].pk}')



@solo_ufficio
def carichi_rinvia(request):
    """Il vettore ha detto sì: scarica il giorno lavorativo dopo (step 3)."""
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else '?v=IN'
    if request.method == 'POST':
        vettore = Vettore.objects.filter(pk=request.POST['vettore']).first() if request.POST.get('vettore', '').isdigit() else None
        giorno = _data(request.POST.get('giorno'))
        if vettore and giorno:
            spostati, dopo = lg.rinvia(vettore, giorno, request.user)
            if spostati:
                messages.success(request, f'{vettore}: {_plurale(len(spostati), "carico scarica", "carichi scaricano")} {lg.nome_giorno(dopo)} invece di {lg.nome_giorno(giorno)}.')
                prev = lg.previsione(lg.lunedi_di(dopo))
                t = prev['per_giorno'][dopo.weekday()]
                if prev['soglia'] and t > prev['soglia']:
                    messages.warning(request, f'Attenzione: ora {lg.nome_giorno(dopo)} arrivano ~{t:.0f} t, sopra la soglia di {prev["soglia"]} t.')
            else:
                messages.error(request, 'Nessun carico da rinviare per questo vettore.')
    return redirect(reverse('turni:tr_carichi') + torna)



@solo_ufficio
def carichi_ddt(request):
    """I DDT scaricati che il vettore manda la sera: si incolla la lista, l'app la controlla, si registrano quelli che tornano (step 4)."""
    verso = _verso(request)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?v={verso}'
    if request.method != 'POST':
        return redirect(reverse('turni:tr_carichi') + torna)
    testo = request.POST.get('testo', '')[:5000]
    vettore = Vettore.objects.filter(pk=request.POST['vettore']).first() if request.POST.get('vettore', '').isdigit() else None
    righe = lg.controlla_ddt(lg.leggi_ddt(testo), vettore)
    if request.POST.get('azione') == 'registra':
        fatti = lg.registra_ddt(righe, request.user)
        if fatti:
            messages.success(request, f'{_plurale(len(fatti), "DDT registrato", "DDT registrati")}: ' + ', '.join(c.numero_ddt for c in fatti) + '.')
        restano = [r for r in righe if r['esito'] in ('sito', 'non_trovato')]
        if restano:
            messages.warning(request, 'Da controllare: ' + ', '.join(r['numero'] for r in restano) + '.')
        if not righe:
            messages.error(request, 'Nessuna riga da leggere: scrivi un DDT per riga.')
        return redirect(reverse('turni:tr_carichi') + torna)
    if not righe:
        messages.error(request, 'Nessuna riga da leggere: scrivi un DDT per riga (numero, dove, data, peso).')
        return redirect(reverse('turni:tr_carichi') + torna + '#ddt')
    contesto = {
        'occhiello': 'Logistica · DDT scaricati', 'righe': righe, 'testo': testo, 'vettore': vettore, 'torna': torna, 'verso': verso,
        'buoni': sum(1 for r in righe if r['esito'] == 'ok'), 'url': reverse('turni:tr_carichi_ddt'),
        'indietro': reverse('turni:tr_carichi') + torna,
        'titolo_pagina': 'Trasporti · DDT scaricati', 'schede': _schede('Carichi'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_ddt.html', contesto)


@solo_ufficio
def carichi_soglia(request):
    """La soglia di tonnellate al giorno e le consegne dirette stimate (step 3)."""
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else '?v=IN'
    if request.method == 'POST':
        imp = ImpostazioniLogistica.attuali()
        soglia, dirette = request.POST.get('soglia_t', ''), request.POST.get('dirette_t', '')
        if not soglia.isdigit() or not (dirette or '0').isdigit():
            messages.error(request, 'Scrivi le tonnellate come numero intero.')
            return redirect(reverse('turni:tr_carichi') + torna + '#soglia')
        imp.soglia_t, imp.dirette_t, imp.modificate_da = int(soglia), int(dirette or 0), request.user
        imp.save()
        messages.success(request, f'Soglia {imp.soglia_t} t al giorno · consegne dirette stimate {imp.dirette_t} t al giorno.')
    return redirect(reverse('turni:tr_carichi') + torna)


@solo_ufficio
def carico(request, pk):
    """Le azioni sul carico scelto: affida, togli l'affidamento, sposta di giorno, ricevuto/consegnato, annulla."""
    c = get_object_or_404(Carico.objects.select_related('luogo', 'vettore', 'autista'), pk=pk)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?v={c.verso}&sett={lg.lunedi_di(c.giorno):%Y-%m-%d}&sel={c.pk}'
    if request.method == 'POST':
        azione, chi = request.POST.get('azione'), request.user
        if azione == 'affida':
            scelta = request.POST.get('chi', '')
            vettore = Vettore.objects.filter(pk=scelta[1:]).first() if scelta.startswith('v') and scelta[1:].isdigit() else None
            autista = Dipendente.objects.filter(pk=scelta[1:]).first() if scelta.startswith('a') and scelta[1:].isdigit() else None
            if vettore or autista:
                lg.affida(c, vettore, autista, chi)
                messages.success(request, f'Carico affidato a {c.affidato_a}.')
            else:
                messages.error(request, 'Scegli il vettore o il nostro autista.')
        elif azione == 'togli':
            lg.togli_affidamento(c, chi)
            messages.success(request, 'Il carico torna da affidare.')
        elif azione == 'sposta':
            giorno = _data(request.POST.get('giorno'))
            if giorno is None:
                messages.error(request, 'Scegli il giorno.')
            else:
                lg.sposta(c, giorno, chi)
                messages.success(request, f'Carico spostato a {lg.nome_giorno(giorno)}.')
                torna = f'?v={c.verso}&sett={lg.lunedi_di(giorno):%Y-%m-%d}&sel={c.pk}'
        elif azione == 'partito':
            ddt = ' '.join(request.POST.get('numero_ddt', '').split())[:40]
            if not ddt:
                messages.error(request, 'Scrivi il numero del DDT.')
            else:
                lg.partito(c, ddt, _data(request.POST.get('il')), _decimale(request.POST.get('peso')), chi)
                messages.success(request, f'Carico partito con il DDT {ddt}.')
        elif azione == 'arrivato':
            lg.arrivato(c, ' '.join(request.POST.get('numero_ddt', '').split())[:40], _decimale(request.POST.get('peso')), chi,
                        il=_data(request.POST.get('il')))
            messages.success(request, f'Carico segnato «{c.nome_stato.lower()}».')
        elif azione == 'annulla':
            lg.annulla(c, ' '.join(request.POST.get('motivo', '').split())[:200], chi)
            messages.success(request, 'Carico annullato: resta nella cronologia.')
            torna = f'?v={c.verso}&sett={lg.lunedi_di(c.giorno):%Y-%m-%d}'
    return redirect(reverse('turni:tr_carichi') + torna)


# ---------------------------------------------------------------- Prodotti

def _mezzi_testo(ammessi, preferito):
    nomi = dict(MEZZI_DI_CARICO)
    lista = ammessi or [k for k, _ in MEZZI_DI_CARICO]
    return ' · '.join(f'{nomi[k]}{" ★ preferito" if k == preferito else ""}' for k in lista if k in nomi) if ammessi or preferito else 'tutti'


@solo_ufficio
def prodotti(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    tutti = Prodotto.objects.filter(attivo=True)
    if q:
        tutti = tutti.filter(Q(nome__icontains=q) | Q(cer__icontains=q))
    voci = [('', 'Tutti', tutti.count())] + [(k, n, tutti.filter(natura=k).count()) for k, n in Prodotto.Natura.choices if tutti.filter(natura=k).exists()]
    scelti = tutti.filter(natura=f) if f else tutti
    toni = {'IN': 'verde', 'MPS': 'blu', 'TERZI': 'arancio', 'GIRO': 'grigio', 'SCARTO': 'grigio'}
    elenco = [{'titolo': p.nome, 'sotto': ' · '.join(x for x in (p.get_natura_display(), f'CER {p.cer}' if p.cer else '') if x),
               'pill': [(p.get_natura_display(), toni[p.natura])] + ([('Esempio', 'grigio')] if p.esempio else []),
               'url': f'?id={p.pk}' + (f'&f={f}' if f else ''), 'scelto': request.GET.get('id') == str(p.pk)} for p in scelti]
    scheda = None
    if request.GET.get('id'):
        p = get_object_or_404(Prodotto, pk=request.GET['id'])
        nomi = dict(MEZZI_DI_CARICO)
        campi = [('Natura', p.get_natura_display() + (' · rifiuto' if p.rifiuto else ' · non è un rifiuto')), ('Codice CER', p.cer or '—'),
                 ('Peso medio a carico', f'{p.peso_medio_t:g} t' if p.peso_medio_t is not None else 'da inserire'),
                 ('Con quali mezzi', _mezzi_testo(p.ammessi(), p.mezzo_preferito))]
        campi += [(f'Eccezione · {e.luogo}', f'solo {nomi.get(e.mezzo, e.mezzo).lower()}' + (f' · {e.nota}' if e.nota else '')) for e in p.eccezioni.select_related('luogo')]
        campi.append(('Note', p.note or '—'))
        scheda = {'titolo': p.nome, 'sotto': p.get_natura_display(), 'badge': (p.get_natura_display(), toni[p.natura]), 'campi': campi,
                  'nota': "Quando un prodotto va bene con più mezzi, nel carico l'app propone il preferito; l'eccezione del sito vince sempre.",
                  'avviso': ("Dato d'esempio: si aggiorna quando carichi i dati veri", 'arancio') if p.esempio else None,
                  'tasti': [('Modifica', reverse('turni:tr_modifica', args=['prodotto', p.pk])),
                            ('+ Eccezione per sito', f'{reverse("turni:tr_nuovo", args=["eccezione"])}?prodotto={p.pk}')]}
    contesto = {
        'occhiello': 'Anagrafiche · cosa trasportiamo e con quale mezzo',
        'nuovo': ('+ Nuovo prodotto', reverse('turni:tr_nuovo', args=['prodotto'])),
        'cerca': 'Cerca prodotto o CER', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': '', 'vuoto': 'Nessun prodotto: aggiungilo con «+ Nuovo prodotto».',
    }
    return _pagina(request, 'Prodotti', contesto)


# ---------------------------------------------------------------- Vettori

@solo_ufficio
def vettori(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    tutti = Vettore.objects.filter(attivo=True)
    if q:
        tutti = tutti.filter(Q(nome__icontains=q) | Q(tratte__icontains=q))
    voci = [('', 'Tutti', tutti.count())] + [(k, n.split(' (')[0], tutti.filter(accordo=k).count()) for k, n in Vettore.Accordo.choices]
    scelti = tutti.filter(accordo=f) if f else tutti
    elenco = [{'titolo': v.nome, 'sotto': v.mezzi or v.tratte or '—',
               'pill': [('Contratto' if v.accordo == 'CONTRATTO' else 'Spot', 'verde' if v.accordo == 'CONTRATTO' else 'arancio'),
                        (v.get_scarico_display(), 'grigio')] + ([('Esempio', 'grigio')] if v.esempio else []),
               'url': f'?id={v.pk}' + (f'&f={f}' if f else ''), 'scelto': request.GET.get('id') == str(v.pk)} for v in scelti]
    scheda = None
    if request.GET.get('id'):
        v = get_object_or_404(Vettore, pk=request.GET['id'])
        autisti = ', '.join(a.nome for a in v.autisti.filter(attivo=True)) or 'nessuno in elenco'
        scheda = {'titolo': v.nome, 'sotto': f'Vettore esterno · {v.get_accordo_display().lower()}',
                  'badge': ('Contratto' if v.accordo == 'CONTRATTO' else 'Spot', 'verde' if v.accordo == 'CONTRATTO' else 'arancio'),
                  'campi': [('Referente', ' · '.join(x for x in (v.referente, v.telefono) if x) or 'da inserire'), ('Email', v.email or 'da inserire'),
                            ('Come lavora', v.get_scarico_display()), ('Può tenere il carico un giorno in più', 'sì' if v.puo_trattenere else 'no'),
                            ('Tratte abituali', v.tratte or '—'), ('Mezzi', v.mezzi or '—'), ('Autisti', autisti), ('Note', v.note or '—')],
                  'nota': '«Come lavora» serve a prevedere quante tonnellate entrano ogni giorno (step 3).',
                  'avviso': ("Dato d'esempio: si aggiorna quando carichi i dati veri", 'arancio') if v.esempio else None,
                  'tasti': [('Modifica', reverse('turni:tr_modifica', args=['vettore', v.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · i vettori esterni',
        'nuovo': ('+ Nuovo vettore', reverse('turni:tr_nuovo', args=['vettore'])),
        'cerca': 'Cerca vettore o tratta', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': '', 'vuoto': 'Nessun vettore: aggiungilo con «+ Nuovo vettore».',
    }
    return _pagina(request, 'Vettori', contesto)


# ---------------------------------------------------------------- Nuovo / Modifica

class _Modulo(forms.ModelForm):
    # campi salvati come elenco di codici separati da virgole (mezzi) o di cifre (giorni): nel modulo sono caselle da spuntare
    MULTIPLI = {'mezzi_ammessi': (MEZZI_DI_CARICO, ','), 'giorni_apertura': (GIORNI_SETTIMANA, '')}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for nome, campo in list(self.fields.items()):
            if isinstance(campo.widget, forms.DateInput) or isinstance(campo, forms.DateField):
                campo.widget = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')
            if nome in self.MULTIPLI:
                scelte, sep = self.MULTIPLI[nome]
                valore = getattr(self.instance, nome, '') if self.instance.pk else (self.initial.get(nome) or campo.initial or '')
                iniziale = [x for x in (valore.split(sep) if sep else list(valore)) if x]
                self.initial[nome] = iniziale  # l'iniziale del modulo vince su quello del campo
                self.fields[nome] = forms.MultipleChoiceField(label=campo.label, help_text=campo.help_text, choices=scelte, required=False,
                                                              widget=forms.CheckboxSelectMultiple, initial=iniziale)

    def _unisci(self, nome):
        scelte, sep = self.MULTIPLI[nome]
        ordine = [k for k, _ in scelte]
        return sep.join(sorted(self.cleaned_data.get(nome) or [], key=ordine.index))

    def clean_mezzi_ammessi(self):
        return self._unisci('mezzi_ammessi')

    def clean_giorni_apertura(self):
        return self._unisci('giorni_apertura')


MODULI = {
    'esterno': (AutistaEsterno, ['nome', 'ditta', 'vettore', 'telefono', 'email', 'canale', 'targa_abituale', 'note', 'attivo'], 'turni:tr_driver', 'e', 'autista esterno'),
    'mezzo': (MezzoTrasporto, ['targa', 'tipo', 'marca', 'modello', 'portata_t', 'carica', 'revisione', 'assicurazione', 'compagnia', 'polizza',
                               'tassa', 'codice_gps', 'note', 'attivo'], 'turni:tr_mezzi', 'id', 'mezzo'),
    'cliente': (ClienteTrasporti, ['nome', 'tipo', 'cosa', 'codice_rifiuto', 'fatturazione', 'tariffa', 'email', 'note', 'attivo'], 'turni:tr_clienti', 'id', 'cliente'),
    'luogo': (LuogoTrasporti, ['nome', 'tipo', 'indirizzo', 'referente', 'telefono', 'orari', 'giorni_apertura', 'come_caricano', 'mezzi_ammessi',
                               'mezzo_preferito', 'sosta_gratuita_ore', 'latitudine', 'longitudine', 'raggio_m', 'note', 'attivo'], 'turni:tr_luoghi', 'id', 'luogo'),
    'prodotto': (Prodotto, ['nome', 'natura', 'rifiuto', 'cer', 'peso_medio_t', 'mezzi_ammessi', 'mezzo_preferito', 'note', 'attivo'], 'turni:tr_prodotti', 'id', 'prodotto'),
    'eccezione': (EccezioneProdotto, ['prodotto', 'luogo', 'mezzo', 'nota'], 'turni:tr_prodotti', 'id', 'eccezione'),
    'vettore': (Vettore, ['nome', 'accordo', 'referente', 'telefono', 'email', 'scarico', 'puo_trattenere', 'tratte', 'mezzi', 'note', 'attivo'], 'turni:tr_vettori', 'id', 'vettore'),
    'omologa': (Omologa, ['luogo', 'numero', 'cer', 'rilasciata_il', 'scadenza', 'quantita_t', 'note'], 'turni:tr_luoghi', 'id', 'omologa'),
}
SCHEDA_DI = {'esterno': 'Driver', 'mezzo': 'Mezzi', 'cliente': 'Clienti', 'luogo': 'Luoghi', 'prodotto': 'Prodotti', 'eccezione': 'Prodotti',
             'vettore': 'Vettori', 'omologa': 'Luoghi'}
# dove torna dopo il salvataggio quando la scheda da riaprire non è quella dell'oggetto salvato
TORNA_A = {'eccezione': lambda o: o.prodotto_id, 'omologa': lambda o: o.luogo_id}


@solo_ufficio
def modulo(request, cosa, pk=None):
    if cosa not in MODULI:
        return redirect('turni:tr_driver')
    modello, campi, torna, chiave, nome = MODULI[cosa]
    obj = get_object_or_404(modello, pk=pk) if pk else None
    Form = forms.modelform_factory(modello, form=_Modulo, fields=campi)
    # dal tasto «+ Omologa» o «+ Eccezione per sito» il luogo o il prodotto arriva già scelto
    iniziali = {k: request.GET[k] for k in ('luogo', 'prodotto') if k in campi and request.GET.get(k, '').isdigit()}
    form = Form(request.POST or None, instance=obj, initial=iniziali)
    if request.method == 'POST' and form.is_valid():
        salvato = form.save(commit=False)
        if hasattr(salvato, 'esempio'):
            salvato.esempio = False
        if cosa == 'mezzo':
            salvato.targa = salvato.targa.upper().replace(' ', '')
        salvato.save()
        messages.success(request, f'{nome.capitalize()} salvat{"a" if cosa in ("eccezione", "omologa") else "o"}.')
        return redirect(f'{reverse(torna)}?{chiave}={TORNA_A[cosa](salvato) if cosa in TORNA_A else salvato.pk}')
    contesto = {'form': form, 'titolo_modulo': f'{"Modifica" if obj else "Nuovo"} {nome}', 'annulla': reverse(torna)}
    return _pagina_modulo(request, SCHEDA_DI[cosa], contesto)


def _pagina_modulo(request, attiva, contesto):
    contesto.update({'titolo_pagina': f'Trasporti · {contesto["titolo_modulo"]}', 'schede': _schede(attiva)})
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_modulo.html', contesto)


# ---------------------------------------------------------------- Importa da Excel

@solo_ufficio
def importa(request):
    if request.method == 'POST' and request.FILES.get('file'):
        try:
            esito, saltate = tr.importa_file(request.FILES['file'])
        except Exception as errore:  # il file è dell'utente: diciamo cosa non va invece di dare errore
            messages.warning(request, f'Non riesco a leggere il file: {errore}')
        else:
            messages.success(request, esito)
            for s in saltate[:10]:
                messages.warning(request, f'Saltata: {s}')
        return redirect('turni:tr_importa')
    contesto = {'titolo_pagina': 'Trasporti · Importa da Excel', 'schede': _schede('')}
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_importa.html', contesto)


@solo_ufficio
def scarica_modello(request):
    contenuto = tr.genera_modello()
    risposta = HttpResponse(contenuto, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    risposta['Content-Disposition'] = 'attachment; filename="Trasporti - dati da compilare.xlsx"'
    return risposta


# ---------------------------------------------------------------- Pianificazione (step 2, richiesta #59)

TONI_STATO = {'PROGRAMMATO': 'blu', 'IN_ORARIO': 'verde', 'PROBLEMA': 'arancio', 'IN_RITARDO': 'rosso', 'CONCLUSO': 'grigio', 'ANNULLATO': 'grigio'}


def _giorno(request):
    try:
        return datetime.strptime(request.GET.get('giorno', ''), '%Y-%m-%d').date()
    except ValueError:
        return timezone.localdate()


def _stato_invio(s):
    """Cosa vede l'ufficio sull'invio: per gli interni anche se l'autista ha letto la notifica."""
    if s.stato == Servizio.Stato.ANNULLATO:
        return ('Annullato', 'grigio')
    if not s.inviato_il:
        return ('Da inviare', 'arancio')
    if s.inviato_con == 'APP' and s.autista and s.autista.utente_id:
        letta = (Notifica.objects.filter(utente_id=s.autista.utente_id, creata_il__gte=s.inviato_il, titolo__startswith='Programma di',
                                         letta_il__isnull=False).order_by('letta_il').first())
        if letta:
            return (f'Letto alle {timezone.localtime(letta.letta_il):%H:%M}', 'verde')
        return ("Inviato nell'app, non ancora letto", 'arancio')
    return (f'Inviato con {"WhatsApp" if s.inviato_con == "WHATSAPP" else "email"}', 'verde')


def _plurale(n, uno, tanti):
    return f'{n} {uno if n == 1 else tanti}'


@solo_ufficio
def pianificazione(request):
    giorno = _giorno(request)
    if request.method == 'POST' and request.POST.get('azione') == 'invia_interni':
        autisti, servizi, saltati = tr.invia_interni(giorno, request.user)
        if servizi:
            messages.success(request, f"Programma inviato nell'app: {_plurale(servizi, 'servizio', 'servizi')} a {_plurale(autisti, 'autista', 'autisti')}.")
        elif not saltati:
            messages.info(request, "Non c'è niente da inviare agli autisti interni.")
        for x in saltati[:8]:
            messages.warning(request, f'Non inviato {x}')
        return redirect(f'{reverse("turni:tr_pianificazione")}?giorno={giorno:%Y-%m-%d}')

    primo = giorno.replace(day=1)
    ultimo = primo.replace(day=calendar.monthrange(primo.year, primo.month)[1])
    conta = {}
    for d in Servizio.objects.filter(data__range=(primo, ultimo)).exclude(stato=Servizio.Stato.ANNULLATO).values_list('data', flat=True):
        conta[d] = conta.get(d, 0) + 1
    oggi = timezone.localdate()
    settimane = [[{'giorno': d.day, 'url': f'?giorno={d:%Y-%m-%d}', 'fuori': d.month != primo.month, 'scelto': d == giorno,
                   'oggi': d == oggi, 'servizi': conta.get(d, 0), 'domenica': d.weekday() == 6} for d in sett]
                 for sett in calendar.Calendar().monthdatescalendar(primo.year, primo.month)]
    prima = (primo - timedelta(days=1)).replace(day=1)
    dopo = ultimo + timedelta(days=1)

    servizi = list(Servizio.objects.filter(data=giorno).select_related('cliente', 'carico', 'scarico', 'mezzo', 'semirimorchio', 'autista', 'autista_esterno'))
    elenco = [{'s': s, 'stato': (s.get_stato_display(), TONI_STATO[s.stato]), 'invio': _stato_invio(s),
               'url': reverse('turni:tr_servizio', args=[s.pk])} for s in servizi]
    contesto = {
        'occhiello': 'Pianificazione · dal mese ai servizi del giorno',
        'nuovo': ('+ Nuovo servizio', f'{reverse("turni:tr_servizio_nuovo")}?giorno={giorno:%Y-%m-%d}'),
        'mese': f'{tr.MESI[primo.month].capitalize()} {primo.year}', 'settimane': settimane,
        'prima': f'?giorno={prima:%Y-%m-%d}', 'dopo': f'?giorno={dopo:%Y-%m-%d}',
        'giorno': giorno, 'giorno_nome': tr.nome_giorno(giorno).capitalize(), 'elenco': elenco,
        'da_inviare_interni': sum(1 for s in servizi if s.autista_id and not s.inviato_il and s.stato != 'ANNULLATO'),
        'da_inviare_esterni': sum(1 for s in servizi if s.autista_esterno_id and not s.inviato_il and s.stato != 'ANNULLATO'),
        'url_invio': f'{reverse("turni:tr_invio")}?giorno={giorno:%Y-%m-%d}',
        'stati': [(n, TONI_STATO[k]) for k, n in Servizio.Stato.choices if k in ('PROGRAMMATO', 'IN_ORARIO', 'PROBLEMA', 'IN_RITARDO')],
        'titolo_pagina': 'Trasporti · Pianificazione', 'schede': _schede('Pianificazione'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_pianificazione.html', contesto)


# ---------------------------------------------------------------- Servizi del mese e pre-fatture (step 8, richiesta #65)

def _mese(request):
    try:
        return datetime.strptime(request.GET.get('mese', ''), '%Y-%m').date()
    except ValueError:
        return timezone.localdate().replace(day=1)


def _cliente_scelto(request):
    pk = request.GET.get('cliente', '')
    return ClienteTrasporti.objects.filter(pk=pk).first() if pk.isdigit() else None


@solo_ufficio
def servizi(request):
    primo = _mese(request)
    cliente = _cliente_scelto(request)
    elenco_servizi = tr.servizi_del_mese(primo, cliente)
    righe = tr.prefatture(elenco_servizi)
    prima = (primo - timedelta(days=1)).replace(day=1)
    dopo = (primo + timedelta(days=32)).replace(day=1)
    extra = f'&cliente={cliente.pk}' if cliente else ''
    clienti_mese = (ClienteTrasporti.objects.filter(servizi__data__year=primo.year, servizi__data__month=primo.month)
                    .exclude(servizi__stato=Servizio.Stato.ANNULLATO).distinct().order_by('nome'))
    elenco = [{'s': s, 'stato': (s.get_stato_display(), TONI_STATO[s.stato]), 'fir': tr.ha_fir(s),
               'url': reverse('turni:tr_servizio', args=[s.pk])} for s in elenco_servizi]
    contesto = {
        'occhiello': 'Servizi · tutti i viaggi del mese e il riepilogo da fatturare',
        'nuovo': ('+ Nuovo servizio', reverse('turni:tr_servizio_nuovo')),
        'mese': f'{tr.MESI[primo.month].capitalize()} {primo.year}', 'mese_valore': f'{primo:%Y-%m}',
        'prima': f'?mese={prima:%Y-%m}{extra}', 'dopo': f'?mese={dopo:%Y-%m}{extra}',
        'clienti': clienti_mese, 'cliente': cliente, 'elenco': elenco, 'righe': righe,
        'tonnellate': sum((s.quantita_t or 0) for s in elenco_servizi),
        'url_excel': f'{reverse("turni:tr_servizi_excel")}?mese={primo:%Y-%m}{extra}',
        'titolo_pagina': 'Trasporti · Servizi', 'schede': _schede('Servizi'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_servizi.html', contesto)


@solo_ufficio
def servizi_excel(request):
    primo = _mese(request)
    cliente = _cliente_scelto(request)
    elenco_servizi = tr.servizi_del_mese(primo, cliente)
    contenuto = tr.excel_servizi(primo, elenco_servizi, tr.prefatture(elenco_servizi))
    nome = f'Trasporti {primo:%Y-%m}' + (f' - {cliente.nome}' if cliente else '')
    nome = ''.join(c for c in nome if c.isalnum() or c in ' -_.')
    risposta = HttpResponse(contenuto, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    risposta['Content-Disposition'] = f'attachment; filename="{nome}.xlsx"'
    return risposta


class ModuloServizio(forms.ModelForm):
    class Meta:
        model = Servizio
        fields = ['data', 'cliente', 'carico', 'ora_carico', 'scarico', 'ora_scarico', 'cosa', 'quantita_t',
                  'mezzo', 'semirimorchio', 'autista', 'autista_esterno', 'imbarco_il', 'sbarco_il', 'numero_fir', 'arrivato_il', 'peso_destino_t', 'note']
        widgets = {'data': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'arrivato_il': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'imbarco_il': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
                   'sbarco_il': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
                   'ora_carico': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                   'ora_scarico': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M')}

    def __init__(self, *a, giorno=None, **k):
        super().__init__(*a, **k)
        giorno = giorno or timezone.localdate()
        f = self.fields
        f['cliente'].queryset = ClienteTrasporti.objects.filter(attivo=True)
        f['carico'].queryset = LuogoTrasporti.objects.filter(attivo=True)
        f['scarico'].queryset = LuogoTrasporti.objects.filter(attivo=True)
        trainanti = [MezzoTrasporto.Tipo.TRATTORE, MezzoTrasporto.Tipo.AUTOCARRO]
        f['mezzo'].queryset = MezzoTrasporto.objects.filter(attivo=True, tipo__in=trainanti)
        f['semirimorchio'].queryset = MezzoTrasporto.objects.filter(attivo=True).exclude(tipo__in=trainanti)
        f['semirimorchio'].label = 'Semirimorchio, cisterna o vasca'

        def etichetta_mezzo(m):
            blocchi = tr.blocchi_mezzo(m, giorno)
            return f'{m.targa} · {m.get_tipo_display()}' + (f' · {", ".join(blocchi)}' if blocchi else '')

        f['mezzo'].label_from_instance = etichetta_mezzo
        f['semirimorchio'].label_from_instance = etichetta_mezzo
        f['autista'].queryset = tr.autisti_dipendenti()
        f['autista'].label_from_instance = lambda d: d.nome_breve + (' · in turno' if tr.in_turno_oggi(d, giorno) else ' · non in turno quel giorno')
        f['autista_esterno'].queryset = AutistaEsterno.objects.filter(attivo=True)
        f['autista_esterno'].label = 'oppure autista esterno'

    def clean(self):
        d = super().clean()
        if d.get('autista') and d.get('autista_esterno'):
            raise forms.ValidationError('Scegli un solo autista: interno oppure esterno.')
        return d


@solo_ufficio
def servizio(request, pk=None):
    obj = get_object_or_404(Servizio, pk=pk) if pk else None
    giorno = obj.data if obj else _giorno(request)
    if request.method == 'POST':
        try:
            giorno = datetime.strptime(request.POST.get('data', ''), '%Y-%m-%d').date()
        except ValueError:
            pass
    form = ModuloServizio(request.POST or None, instance=obj, giorno=giorno, initial=None if obj else {'data': giorno})
    problemi = []
    if request.method == 'POST' and form.is_valid():
        azione = request.POST.get('azione', 'salva')
        s = form.save(commit=False)
        torna = f'{reverse("turni:tr_pianificazione")}?giorno={s.data:%Y-%m-%d}'
        if azione == 'annulla_servizio' and obj:
            s.stato = Servizio.Stato.ANNULLATO
            s.save()
            messages.success(request, f'{s.numero} annullato.')
            return redirect(torna)
        problemi = tr.problemi_invio(s) if azione == 'invia' else []
        if not problemi:
            if not s.pk:
                s.creato_da = request.user
            if obj and obj.inviato_il and form.changed_data:
                s.inviato_il, s.inviato_con = None, ''  # cambiato dopo l'invio: va mandato di nuovo
            s.save()
            if azione == 'invia' and s.autista_id:
                _, inviati, saltati = tr.invia_interni(s.data, request.user)
                for x in saltati[:3]:
                    messages.warning(request, f'Non inviato {x}')
                if inviati:
                    messages.success(request, f"{s.numero} inviato a {s.autista.nome_breve} nell'app.")
                return redirect(torna)
            if azione == 'invia' and s.autista_esterno_id:
                messages.success(request, f'{s.numero} salvato: ecco il messaggio pronto per {s.autista_esterno}.')
                return redirect(f'{reverse("turni:tr_invio")}?giorno={s.data:%Y-%m-%d}')
            messages.success(request, f'{s.numero} salvato.')
            return redirect(torna)
    titolo = f'{obj.numero} · {obj.get_stato_display()}' if obj else 'Nuovo servizio'
    contesto = {
        'occhiello': 'Pianificazione · un solo modulo per tutto il servizio', 'form': form, 'obj': obj, 'problemi': problemi,
        'titolo_modulo': titolo, 'annulla': f'{reverse("turni:tr_pianificazione")}?giorno={giorno:%Y-%m-%d}',
        'avvisi_mezzi': [f'{m.targa}: {b}' for m in MezzoTrasporto.objects.filter(attivo=True) for b in tr.blocchi_mezzo(m, giorno)],
        'titolo_pagina': f'Trasporti · {titolo}', 'schede': _schede('Pianificazione'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_servizio.html', contesto)


@solo_ufficio
def invio(request):
    giorno = _giorno(request)
    if request.method == 'POST':
        if request.POST.get('azione') == 'invia_interni':
            autisti, servizi, saltati = tr.invia_interni(giorno, request.user)
            if servizi:
                messages.success(request, f"Programma inviato nell'app a {_plurale(autisti, 'autista', 'autisti')}.")
            for x in saltati[:8]:
                messages.warning(request, f'Non inviato {x}')
        elif request.POST.get('azione') == 'segna':
            canale = 'EMAIL' if request.POST.get('canale') == 'EMAIL' else 'WHATSAPP'
            n = Servizio.objects.filter(data=giorno, autista_esterno_id=request.POST.get('esterno'), inviato_il__isnull=True).exclude(
                stato=Servizio.Stato.ANNULLATO).update(inviato_il=timezone.now(), inviato_con=canale)
            messages.success(request, f"Segnato come inviato ({_plurale(n, 'servizio', 'servizi')}).")
        return redirect(f'{reverse("turni:tr_invio")}?giorno={giorno:%Y-%m-%d}')

    servizi = list(Servizio.objects.filter(data=giorno).exclude(stato=Servizio.Stato.ANNULLATO).select_related(
        'carico', 'scarico', 'mezzo', 'semirimorchio', 'autista', 'autista_esterno'))
    interni, esterni = {}, {}
    for s in servizi:
        if s.autista_id:
            interni.setdefault(s.autista, []).append(s)
        elif s.autista_esterno_id:
            esterni.setdefault(s.autista_esterno, []).append(s)
    righe_interni = [{'nome': a.nome_breve, 'quanti': _plurale(len(v), 'servizio', 'servizi'), 'stato': _stato_invio(v[-1]), 'senza_app': not a.utente_id}
                     for a, v in interni.items()]
    oggetto = f'Sarco · programma di {tr.nome_giorno(giorno)}'
    blocchi = []
    for e, v in esterni.items():
        canale = request.GET.get(f'canale{e.pk}', e.canale)
        testo = tr.messaggio(v, str(e))
        blocchi.append({'e': e, 'testo': testo, 'canale': canale, 'stato': _stato_invio(v[-1]), 'oggetto': oggetto, 'id': f'msg-{e.pk}',
                        'whatsapp': tr.link_whatsapp(e.telefono, testo), 'email': tr.link_email(e.email, oggetto, testo),
                        'url_wa': f'?giorno={giorno:%Y-%m-%d}&canale{e.pk}=WHATSAPP', 'url_em': f'?giorno={giorno:%Y-%m-%d}&canale{e.pk}=EMAIL'})
    contesto = {
        'occhiello': 'Pianificazione · invio del programma', 'giorno_nome': tr.nome_giorno(giorno).capitalize(), 'giorno': giorno,
        'interni': righe_interni, 'blocchi': blocchi, 'quanti': _plurale(len(servizi), 'servizio', 'servizi'),
        'da_inviare_interni': sum(1 for v in interni.values() for s in v if not s.inviato_il),
        'torna': f'{reverse("turni:tr_pianificazione")}?giorno={giorno:%Y-%m-%d}',
        'titolo_pagina': 'Trasporti · Invia il programma', 'schede': _schede('Pianificazione'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_invio.html', contesto)


# ---------------------------------------------------------------- Dashboard (step 3, richiesta #60)

FASI = [('posizionamento', 'Posizionamento'), ('carico', 'Carico'), ('transito', 'In transito'), ('scarico', 'Scarico'), ('nave', 'In nave'),
        ('problemi', 'Problemi')]


def _minuti(t):
    return t.hour * 60 + t.minute if t else None


def fase_e_posizione(s, adesso):
    """Fase del servizio e punto del percorso (0..1) ricavati dagli orari pianificati.
    Con l'app dell'autista (step 5) e il GPS (step 6) diventeranno quelli veri."""
    if s.stato == Servizio.Stato.CONCLUSO:
        return 'concluso', 'Concluso', None
    if s.data != adesso.date():
        return 'posizionamento', 'Posizionamento', None
    ora, c, sc = adesso.hour * 60 + adesso.minute, _minuti(s.ora_carico), _minuti(s.ora_scarico)
    if c is None or ora < c:
        return 'posizionamento', 'Posizionamento', 0.0 if c is not None else None
    if ora < c + 30:
        return 'carico', 'Carico', 0.0
    if sc is None:
        return 'transito', 'In transito', 0.5
    if ora < sc:
        return 'transito', 'In transito', max(0.05, min(0.95, (ora - c - 30) / max(1, sc - c - 30)))
    if ora < sc + 30:
        return 'scarico', 'Scarico', 1.0
    return 'concluso', 'Concluso', 1.0


@solo_ufficio
def dashboard(request):
    from . import gps
    from . import mappa_trasporti as mt

    adesso = timezone.localtime()
    oggi = adesso.date()
    dal_gps = gps.aggiorna_oggi(adesso)  # step 6: stati, arrivo stimato, mezzo fermo, in nave
    vista = 'sicilia' if request.GET.get('vista') == 'sicilia' else 'italia'
    filtro = request.GET.get('f', '')
    scelto = None
    if request.GET.get('s', '').isdigit():
        scelto = Servizio.objects.filter(pk=int(request.GET['s'])).select_related(
            'cliente', 'carico', 'scarico', 'mezzo', 'semirimorchio', 'autista', 'autista_esterno').first()
    servizi = list(Servizio.objects.filter(data=oggi).exclude(stato=Servizio.Stato.ANNULLATO)
                   .select_related('cliente', 'carico', 'scarico', 'mezzo', 'semirimorchio', 'autista', 'autista_esterno'))

    def url_dash(f=filtro, v=vista, s=None):
        q = [x for x in (f'f={f}' if f else '', 'vista=sicilia' if v == 'sicilia' else '', f's={s}' if s else '') if x]
        return '?' + '&'.join(q)

    righe = []
    for s in servizi:
        chiave, fase, pos = fase_e_posizione(s, adesso)
        g = dal_gps.get(s.pk) or {}
        punto, gps_testo = None, ''
        if g.get('nave'):
            chiave, fase, pos = 'nave', 'In nave', None
            gps_testo = f'sbarco previsto {timezone.localtime(s.sbarco_il):%H:%M}' if s.sbarco_il else 'in nave'
        elif g.get('recente'):
            punto = mt.proietta(float(g['ultima'].latitudine), float(g['ultima'].longitudine))
            if g.get('fermo_min', 0) >= gps.FERMO_DOPO_MIN:
                gps_testo = f'fermo da {g["fermo_min"]} min'
            elif g.get('eta'):
                gps_testo = f'arrivo ~{timezone.localtime(g["eta"]):%H:%M}'
        righe.append({'s': s, 'fase_chiave': chiave, 'fase': fase, 'pos': pos, 'punto': punto, 'gps': gps_testo,
                      'stato': (s.get_stato_display(), TONI_STATO[s.stato]),
                      'url': url_dash(s=s.pk), 'scelto': scelto is not None and s.pk == scelto.pk,
                      'evidenza': 'problema' if s.stato == 'PROBLEMA' else ('ritardo' if s.stato == 'IN_RITARDO' else '')})
    conta = {k: sum(1 for r in righe if (r['s'].stato == 'PROBLEMA' if k == 'problemi' else r['fase_chiave'] == k)) for k, _ in FASI}
    if filtro == 'problemi':
        scelte = [r for r in righe if r['s'].stato == 'PROBLEMA']
    elif filtro:
        scelte = [r for r in righe if r['fase_chiave'] == filtro]
    else:
        scelte = righe
    filtri = [{'nome': 'Tutti i mezzi', 'n': len(righe), 'url': url_dash(f=''), 'attivo': not filtro, 'problemi': False}]
    filtri += [{'nome': n, 'n': conta[k], 'url': url_dash(f=k), 'attivo': filtro == k, 'problemi': k == 'problemi'} for k, n in FASI]

    percorsi = []
    for r in scelte:
        da, a = mt.posizione(r['s'].carico), mt.posizione(r['s'].scarico)
        if da and a:
            percorsi.append({'da': da, 'a': a, 'stato': 'NAVE' if r['fase_chiave'] == 'nave' else r['s'].stato, 'pos': r['pos'], 'punto': r['punto'],
                             'url': r['url'], 'scelto': r['scelto'],
                             'titolo': f'{r["s"].numero} · {r["s"].chi_guida} · {r["s"].tratta}', 'da_nome': str(r['s'].carico), 'a_nome': str(r['s'].scarico)})
    senza_posizione = sorted({str(l) for r in scelte for l in (r['s'].carico, r['s'].scarico) if l and mt.posizione(l) is None})
    problema = next((r for r in righe if r['s'].stato == 'PROBLEMA'), None)
    contesto = {
        'occhiello': f'Dashboard · {tr.nome_giorno(oggi)} · {_plurale(len(righe), "servizio", "servizi")} oggi',
        'nuovo': ('+ Nuovo servizio', f'{reverse("turni:tr_servizio_nuovo")}?giorno={oggi:%Y-%m-%d}'),
        'aggiornato': f'{adesso:%H:%M}',
        'numeri': [('Servizi oggi', len(righe), 'blu'), ('In orario', sum(1 for r in righe if r['s'].stato == 'IN_ORARIO'), 'verde'),
                   ('Problemi', sum(1 for r in righe if r['s'].stato == 'PROBLEMA'), 'arancio'), ('In ritardo', sum(1 for r in righe if r['s'].stato == 'IN_RITARDO'), 'rosso')],
        'filtri': filtri, 'elenco': scelte, 'mappa': mt.svg(percorsi, vista), 'vista': vista,
        'url_italia': url_dash(v='italia', s=scelto.pk if scelto else None), 'url_sicilia': url_dash(v='sicilia', s=scelto.pk if scelto else None),
        'senza_posizione': senza_posizione, 'problema': None if scelto else problema,
        'legenda': [(n, k) for k, n in Servizio.Stato.choices if k in ('PROGRAMMATO', 'IN_ORARIO', 'PROBLEMA', 'IN_RITARDO')]
                   + ([('In nave', 'NAVE')] if conta['nave'] else []),
        'con_gps': any(r['punto'] for r in righe),
        'titolo_pagina': 'Trasporti · Dashboard', 'schede': _schede('Dashboard'),
    }
    if scelto:
        contesto['d'] = _dettaglio(scelto, url_dash(s=None))
        contesto['d']['gps'] = _testo_gps(scelto, dal_gps.get(scelto.pk) or gps.situazione(scelto, adesso), adesso)
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_dashboard.html', contesto)


def _dettaglio(s, chiudi):
    """Il pannello a destra della Dashboard (step 4, richiesta #61): dati, cronologia, documenti e Intervieni."""
    from .models import DocumentoServizio

    docs = list(s.documenti.all())
    presenti = {d.tipo for d in docs}
    if s.numero_fir:
        presenti.add('FIR')
    attesi = [n for k, n in DocumentoServizio.Tipo.choices if k in ('FIR', 'DDT') and k not in presenti]
    da_mandare = s.eventi.exclude(messaggio='').order_by('-quando', '-pk').first()
    telefono = s.autista_esterno.telefono if s.autista_esterno_id else ''
    canali = []
    if da_mandare:
        oggetto = f'Sarco Trasporti · {s.numero} del {s.data:%d/%m}'
        if da_mandare.tipo == 'RITARDO' and s.cliente_id and s.cliente.email:
            canali.append((f'Email a {s.cliente}', tr.link_email(s.cliente.email, oggetto, da_mandare.messaggio)))
        if s.autista_esterno_id:
            ae = s.autista_esterno
            if ae.email:
                canali.append((f'Email a {ae.nome}', tr.link_email(ae.email, oggetto, da_mandare.messaggio)))
            canali.append((f'WhatsApp a {ae.nome}', tr.link_whatsapp(ae.telefono, da_mandare.messaggio)))
    q = s.quantita_t
    return {
        's': s, 'stato': (s.get_stato_display(), TONI_STATO[s.stato]), 'chiudi': chiudi,
        'cosa': ' · '.join(x for x in (s.cosa, tr._quantita(s) if q is not None else '') if x) or 'cosa e quantità da definire',
        'autista_sotto': 'dipendente' if s.autista_id else ('esterno' + (f' · {s.autista_esterno.ditta}' if s.autista_esterno.ditta else '') if s.autista_esterno_id else ''),
        'mezzo_sotto': (', '.join(tr.blocchi_mezzo(s.mezzo, s.data)) or s.mezzo.get_tipo_display()) if s.mezzo_id else '',
        'semi_sotto': (f'portata {format(s.semirimorchio.portata_t.normalize(), "f")} t' if s.semirimorchio.portata_t else s.semirimorchio.get_tipo_display()) if s.semirimorchio_id else '',
        'cronologia': tr.cronologia(s), 'documenti': docs, 'attesi': attesi, 'tipi_documento': DocumentoServizio.Tipo.choices,
        'da_mandare': da_mandare, 'canali': canali, 'telefono': telefono,
        'minuti': tr.MINUTI_RITARDO, 'motivi': tr.MOTIVI_RITARDO, 'aperto': s.stato not in (Servizio.Stato.CONCLUSO, Servizio.Stato.ANNULLATO),
        'avvisa_autista_app': bool(s.autista_id and s.autista.utente_id),
        'intervieni': reverse('turni:tr_intervieni', args=[s.pk]), 'modifica': reverse('turni:tr_servizio', args=[s.pk]),
    }


def _testo_gps(s, g, adesso):
    """Una riga per il dettaglio: cosa dice il GPS del mezzo."""
    if g.get('nave'):
        return 'In nave: il segnale non arriva, non è un problema' + (f' · sbarco previsto {timezone.localtime(s.sbarco_il):%d/%m %H:%M}' if s.sbarco_il else '')
    u = g.get('ultima')
    if not u:
        return 'Nessuna posizione ricevuta oggi · arriveranno dall\'app dell\'autista e dal GPS dei mezzi'
    parti = [f'Posizione delle {timezone.localtime(u.quando):%H:%M} ({u.get_fonte_display()})']
    if u.velocita_kmh is not None:
        parti.append(f'{u.velocita_kmh} km/h')
    if not g.get('recente'):
        parti.append(f'nessuna posizione da {int((adesso - u.quando).total_seconds() // 60)} minuti')
    elif g.get('fermo_min', 0) >= 1:
        parti.append(f'fermo da {g["fermo_min"]} min')
    if g.get('recente') and g.get('km') is not None:
        parti.append(f'{g["km"]} km allo scarico, arrivo stimato {timezone.localtime(g["eta"]):%H:%M}')
    return ' · '.join(parti)


@solo_ufficio
def intervieni(request, pk):
    """Le azioni del pannello: Segnala ritardo, Scrivi all'autista, Segna concluso, Aggiungi documento."""
    from .models import DocumentoServizio, EventoServizio

    s = get_object_or_404(Servizio.objects.select_related('cliente', 'carico', 'scarico', 'autista', 'autista_esterno'), pk=pk)
    torna = request.POST.get('torna', '')
    torna = torna if torna.startswith('?') else f'?s={s.pk}'
    if request.method != 'POST':
        return redirect(reverse('turni:tr_dashboard') + torna)
    azione = request.POST.get('azione')
    if azione == 'ritardo':
        scelta = request.POST.get('minuti', '')
        altro = request.POST.get('minuti_altro', '').strip()
        minuti = int(altro) if scelta == 'altro' and altro.isdigit() else (int(scelta) if scelta.isdigit() else 0)
        if not 0 < minuti <= 24 * 60:
            messages.error(request, 'Scegli di quanto è il ritardo.')
            return redirect(reverse('turni:tr_dashboard') + torna + '#ritardo')
        motivo = request.POST.get('motivo', '')
        motivo = motivo if motivo in tr.MOTIVI_RITARDO and motivo != 'Altro' else request.POST.get('motivo_altro', '').strip()[:80]
        avvisa = {a for a in request.POST.getlist('avvisa') if a in ('cliente', 'logistica', 'autista')}
        _, avvisati, avvertenze = tr.segnala_ritardo(s, minuti, motivo, avvisa, request.user)
        messages.success(request, f'{s.numero} segnato in ritardo' + (f': avvisati {", ".join(avvisati)}.' if avvisati else '.'))
        for a in avvertenze:
            messages.warning(request, a[0].upper() + a[1:] + '.')
    elif azione == 'scrivi':
        testo = request.POST.get('testo', '').strip()[:500]
        if not testo:
            messages.error(request, 'Scrivi il messaggio per l\'autista.')
        else:
            esito = tr.scrivi_autista(s, testo, request.user)
            if esito:
                messages.success(request, esito)
            else:
                messages.warning(request, 'Il servizio non ha ancora un autista.')
    elif azione == 'concluso':
        tr.segna_concluso(s, request.user)
        messages.success(request, f'{s.numero} concluso.')
    elif azione == 'fir':
        numero = ' '.join(request.POST.get('numero_fir', '').split())[:40]
        if numero != s.numero_fir:
            s.numero_fir = numero
            s.save(update_fields=['numero_fir'])
            EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.DOCUMENTO, autore=request.user,
                                          testo=f'Numero FIR {numero}' if numero else 'Numero FIR tolto')
            messages.success(request, f'Numero FIR salvato su {s.numero}.' if numero else f'Numero FIR tolto da {s.numero}.')
    elif azione == 'documento':
        tipo, f = request.POST.get('tipo'), request.FILES.get('file')
        if tipo not in DocumentoServizio.Tipo.values or not f:
            messages.error(request, 'Scegli il tipo e il file del documento.')
        elif f.size > 15 * 1024 * 1024:
            messages.error(request, 'Il file è troppo grande (massimo 15 MB).')
        else:
            d = DocumentoServizio.objects.create(servizio=s, tipo=tipo, file=f, nome=f.name[:150], caricato_da=request.user)
            EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.DOCUMENTO, autore=request.user, testo=f'{d.get_tipo_display()} aggiunto')
            messages.success(request, f'{d.get_tipo_display()} aggiunto a {s.numero}.')
    return redirect(reverse('turni:tr_dashboard') + torna)


@solo_ufficio
def documento(request, pk):
    from django.http import FileResponse
    from .models import DocumentoServizio

    d = get_object_or_404(DocumentoServizio, pk=pk)
    try:
        return FileResponse(d.file.open('rb'), filename=d.nome or d.file.name.rsplit('/', 1)[-1])
    except FileNotFoundError:
        messages.error(request, 'Il file non si trova più.')
        return redirect(f'{reverse("turni:tr_dashboard")}?s={d.servizio_id}')


@csrf_exempt
def ricevi_posizione(request):
    """Indirizzo dove i geolocalizzatori (o un servizio che li legge) mandano le posizioni dei mezzi (step 6).
    POST con l'intestazione «X-Trasporti-Token» uguale a TRASPORTI_GPS_TOKEN e un JSON:
    {"mezzo": "FH042MW" (targa o codice GPS), "lat": 37.79, "lon": 12.43, "quando": "2026-12-02T10:15:00+01:00", "velocita": 54}
    oppure una lista di posizioni così. Senza chiave impostata l'indirizzo è chiuso."""
    import hmac
    import json

    from django.conf import settings
    from django.http import JsonResponse
    from django.utils.dateparse import parse_datetime

    from . import gps

    chiave = settings.TRASPORTI_GPS_TOKEN
    if request.method != 'POST':
        return JsonResponse({'errore': 'usa POST'}, status=405)
    if not chiave or not hmac.compare_digest(request.headers.get('X-Trasporti-Token', ''), chiave):
        return JsonResponse({'errore': 'chiave mancante o sbagliata'}, status=403)
    try:
        dati = json.loads(request.body or b'null')
    except ValueError:
        return JsonResponse({'errore': 'JSON non valido'}, status=400)
    voci = dati if isinstance(dati, list) else [dati]
    salvate, scartate = 0, []
    for i, v in enumerate(voci[:500]):
        if not isinstance(v, dict):
            scartate.append({'riga': i, 'motivo': 'non è un oggetto'})
            continue
        mezzo = gps.trova_mezzo(str(v.get('mezzo', '')))
        try:
            lat, lon = float(v['lat']), float(v['lon'])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            scartate.append({'riga': i, 'motivo': 'lat/lon mancanti o sbagliate'})
            continue
        if mezzo is None:
            scartate.append({'riga': i, 'motivo': f'mezzo «{v.get("mezzo", "")}» non trovato'})
            continue
        quando = parse_datetime(str(v['quando'])) if v.get('quando') else None
        if quando is not None and timezone.is_naive(quando):
            quando = timezone.make_aware(quando)
        velocita = v.get('velocita')
        velocita = int(velocita) if isinstance(velocita, (int, float)) and 0 <= velocita < 300 else None
        gps.registra_posizione(mezzo, lat, lon, quando=quando, velocita=velocita)
        salvate += 1
    return JsonResponse({'salvate': salvate, 'scartate': scartate})


@solo_ufficio
def foto_mezzo(request, pk, quale):
    """Le foto delle prese in consegna e dei danni: solo per l'ufficio, non dal link diretto ai file."""
    import mimetypes

    f = get_object_or_404(EventoMezzo, pk=pk).foto2 if quale == 2 else get_object_or_404(EventoMezzo, pk=pk).foto
    if not f:
        raise Http404
    return FileResponse(f.open('rb'), content_type=mimetypes.guess_type(f.name)[0] or 'application/octet-stream')


# ---------------------------------------------------------------- Bozza del programma (Logistica step 7, richiesta #79)

TONO_VOCE = {'DA': 'arancio', 'OK': 'verde', 'NO': 'rosso', 'RIC': 'blu'}


@solo_ufficio
def bozza(request):
    """La bozza della settimana proposta dall'app, una lista per giorno: ogni voce si conferma a mano (alternativa A)."""
    from . import bozza as bz
    from .models import VoceBozza

    oggi = timezone.localdate()
    lunedi = lg.lunedi_di(_data(request.GET.get('da') or request.POST.get('da')) or oggi)
    torna = f'{reverse("turni:tr_bozza")}?da={lunedi:%Y-%m-%d}'
    if request.method == 'POST':
        azione = request.POST.get('azione', '')
        b = bz.attuale(lunedi)
        voce = None
        if request.POST.get('voce', '').isdigit() and b is not None:
            voce = b.voci.filter(pk=request.POST['voce']).first()
        if azione == 'prepara':
            b = bz.prepara(lunedi, request.user)
            n = b.voci.count()
            if n:
                messages.success(request, f'Bozza pronta: {_plurale(n, "voce", "voci")} da confermare una per una.')
            else:
                messages.info(request, 'Nessun carico «Richiesto» in questa settimana: non c\'è niente da proporre.')
        elif azione == 'conferma' and voce is not None:
            if not bz.conferma(voce, request.user):
                messages.error(request, 'Questa voce non ha nessuno che la faccia: usa «Non va» e scegli cosa cambiare.')
            return redirect(f'{torna}#voce-{voce.pk}')
        elif azione == 'riapri' and voce is not None:
            bz.riapri(voce)
            return redirect(f'{torna}#voce-{voce.pk}')
        elif azione == 'non_va' and voce is not None:
            motivo = ' '.join(request.POST.get('motivo', '').split())
            tipo = request.POST.get('motivo_tipo', '')
            if not motivo or tipo not in VoceBozza.Motivo.values:
                messages.error(request, 'Scrivi perché non va e scegli cosa è sbagliato.')
                return redirect(f'{torna}&no={voce.pk}#voce-{voce.pk}')
            if voce.da_guardare:
                nuova = bz.non_va(voce, tipo, motivo, request.user)
                messages.success(request, f'Ricalcolata: ora {nuova.chi} · {nuova.mezzi}. Va confermata come le altre.')
                return redirect(f'{torna}#voce-{nuova.pk}')
        elif azione == 'regola' and voce is not None and bz.regola_possibile(voce):
            bz.salva_regola(voce)
            messages.success(request, f'Regola salvata in Prodotti: {voce.carico.prodotto} per {voce.carico.luogo} solo {voce.get_tipo_mezzo_display().lower()}.')
            return redirect(f'{torna}#voce-{voce.pk}')
        elif azione == 'invia' and b is not None:
            esito = bz.invia(b, request.user)
            if esito is None:
                messages.error(request, 'Prima conferma tutte le voci, una per una.')
            else:
                servizi, vettori, saltati = esito
                messages.success(request, f'Programma inviato: {_plurale(servizi, "servizio", "servizi")} agli autisti Sarco nell\'app, '
                                          f'{_plurale(vettori, "carico affidato", "carichi affidati")} ai vettori (il messaggio è in «Invia il programma» del giorno).')
                for x in saltati[:8]:
                    messages.warning(request, f'Non inviato {x}')
        return redirect(torna)

    b = bz.attuale(lunedi)
    giorni, conti = [], None
    if b is not None:
        no = request.GET.get('no', '')
        per_giorno = {}
        for v in bz.voci_attuali(b):
            per_giorno.setdefault(v.giorno, []).append({
                'v': v, 'tono': TONO_VOCE[v.stato], 'regola': bz.regola_possibile(v), 'apri_no': str(v.pk) == no,
                'regole': [(t, ok) for t, ok in v.regole], 'verso': 'consegna' if v.carico.verso == 'OUT' else 'ritiro',
                'tratta': (f'{bz.sede() or "Sarco"} → {v.carico.luogo}' if v.carico.verso == 'OUT' else f'{v.carico.luogo} → {bz.sede() or "Sarco"}')})
        giorni = [{'nome': tr.nome_giorno(g).capitalize(), 'voci': vv} for g, vv in sorted(per_giorno.items())]
        conti = bz.conteggi(b)
        conti['percento'] = round(100 * conti['confermate'] / conti['tutte']) if conti['tutte'] else 0
    richiesti = Carico.objects.filter(giorno__range=(lunedi, lunedi + timedelta(days=6)), stato=Carico.Stato.RICHIESTO).count()
    contesto = {
        'occhiello': 'Pianificazione · bozza della settimana proposta dall\'app', 'bozza': b, 'giorni': giorni, 'conti': conti,
        'richiesti': richiesti, 'lunedi': lunedi, 'motivi': VoceBozza.Motivo.choices,
        'periodo': f'{lunedi:%d/%m} → {lunedi + timedelta(days=5):%d/%m}', 'questa': lunedi == lg.lunedi_di(oggi),
        'prima': f'?da={lunedi - timedelta(days=7):%Y-%m-%d}', 'dopo': f'?da={lunedi + timedelta(days=7):%Y-%m-%d}',
        'url_pianificazione': f'{reverse("turni:tr_pianificazione")}?giorno={lunedi:%Y-%m-%d}',
        'inviate': BozzaProgramma.objects.filter(lunedi=lunedi, inviata_il__isnull=False).select_related('inviata_da').first(),
        'titolo_pagina': 'Trasporti · Bozza della settimana', 'schede': _schede('Pianificazione'),
    }
    contesto.update(menu_pc(request))
    return render(request, 'turni/pc/trasporti_bozza.html', contesto)

