"""Trasporti su PC, step 1 sul modello DOT (richiesta #58, Giulia 02/12/2026): le anagrafiche.

Ogni pagina ha l'elenco a sinistra (ricerca e filtri con i conteggi) e la scheda a destra, come in DOT.
Disegno approvato da Giulia sulla tela «Dashboard Sarco» (Step 1 · Driver, Mezzi, Clienti, Luoghi).
"""

from django import forms
from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import trasporti as tr
from .models import AutistaEsterno, ClienteTrasporti, Dipendente, LuogoTrasporti, MezzoTrasporto
from .views_pc import menu_pc, solo_ufficio

# le schede di Trasporti, come il menu di DOT: quelle senza pagina arrivano con i prossimi step
SCHEDE = [('Dashboard', None), ('Pianificazione', None), ('Driver', 'turni:tr_driver'), ('Mezzi', 'turni:tr_mezzi'),
          ('Clienti', 'turni:tr_clienti'), ('Luoghi', 'turni:tr_luoghi'), ('Servizi', None), ('Pre-fatture', None)]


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
                  'campi': [('Ditta', e.ditta or 'da definire'), ('Telefono', e.telefono or 'da definire'), ('Targa abituale', e.targa_abituale or 'da definire'),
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
                            ('Dove si trova', 'con il GPS Tracker One (step 6)' + (f' · codice {m.codice_gps}' if m.codice_gps else '')),
                            ('Revisione', data(m.revisione)),
                            ('Assicurazione', data(m.assicurazione) + (f' · {m.compagnia}' if m.compagnia else '')),
                            ('Tassa', data(m.tassa)), ('Note', m.note or '—')],
                  'avviso': avviso, 'tasti': [('Modifica', reverse('turni:tr_modifica', args=['mezzo', m.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · mezzi dallo scadenziario della Logistica',
        'nuovo': ('+ Nuovo mezzo', reverse('turni:tr_nuovo', args=['mezzo'])),
        'cerca': 'Cerca targa o modello', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': 'In ordine di scadenza: prima quelle più vicine.', 'vuoto': 'Nessun mezzo: carica lo scadenziario da «Importa da Excel».',
    }
    return _pagina(request, 'Mezzi', contesto)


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


# ---------------------------------------------------------------- Luoghi

@solo_ufficio
def luoghi(request):
    q, f = request.GET.get('q', '').strip(), request.GET.get('f', '')
    tutti = LuogoTrasporti.objects.filter(attivo=True)
    if q:
        tutti = tutti.filter(Q(nome__icontains=q) | Q(indirizzo__icontains=q))
    voci = [('', 'Tutti', tutti.count())] + [(k, n, tutti.filter(tipo=k).count()) for k, n in LuogoTrasporti.Tipo.choices if tutti.filter(tipo=k).exists()]
    scelti = tutti.filter(tipo=f) if f else tutti
    toni = {'SEDE': 'verde', 'CARICO': 'verde', 'DEST': 'blu', 'PORTO': 'blu', 'INTERNO': 'grigio'}
    elenco = [{'titolo': l.nome, 'sotto': l.indirizzo or l.note or '—', 'pill': [(l.get_tipo_display(), toni[l.tipo])] + ([('Esempio', 'grigio')] if l.esempio else []),
               'url': f'?id={l.pk}' + (f'&f={f}' if f else ''), 'scelto': request.GET.get('id') == str(l.pk)} for l in scelti]
    scheda = None
    if request.GET.get('id'):
        l = get_object_or_404(LuogoTrasporti, pk=request.GET['id'])
        posizione = f'{l.latitudine}, {l.longitudine}' if l.latitudine is not None and l.longitudine is not None else 'da inserire'
        scheda = {'titolo': l.nome, 'sotto': l.get_tipo_display(), 'badge': (l.get_tipo_display(), toni[l.tipo]),
                  'campi': [('Indirizzo', l.indirizzo or 'da inserire'), ('Posizione', posizione), ('Zona di arrivo', f'{l.raggio_m} m'),
                            ('Orari', l.orari or 'da inserire'), ('Referente', l.referente or 'da inserire'), ('Note', l.note or '—')],
                  'nota': 'Quando il GPS entra nella zona di arrivo, arrivo e partenza si segneranno da soli (step 6).',
                  'avviso': ('Dato d\'esempio: si aggiorna quando carichi i dati veri', 'arancio') if l.esempio else None,
                  'tasti': [('Modifica', reverse('turni:tr_modifica', args=['luogo', l.pk]))]}
    contesto = {
        'occhiello': 'Anagrafiche · dove si carica e si scarica',
        'nuovo': ('+ Nuovo luogo', reverse('turni:tr_nuovo', args=['luogo'])),
        'cerca': 'Cerca luogo', 'filtri': _filtri(request, voci, f), 'elenco': elenco, 'scheda': scheda,
        'piede': '', 'vuoto': 'Nessun luogo.',
    }
    return _pagina(request, 'Luoghi', contesto)


# ---------------------------------------------------------------- Nuovo / Modifica

class _Modulo(forms.ModelForm):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.DateInput) or isinstance(campo, forms.DateField):
                campo.widget = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


MODULI = {
    'esterno': (AutistaEsterno, ['nome', 'ditta', 'telefono', 'targa_abituale', 'note', 'attivo'], 'turni:tr_driver', 'e', 'autista esterno'),
    'mezzo': (MezzoTrasporto, ['targa', 'tipo', 'marca', 'modello', 'portata_t', 'carica', 'revisione', 'assicurazione', 'compagnia', 'polizza',
                               'tassa', 'codice_gps', 'note', 'attivo'], 'turni:tr_mezzi', 'id', 'mezzo'),
    'cliente': (ClienteTrasporti, ['nome', 'tipo', 'cosa', 'codice_rifiuto', 'fatturazione', 'tariffa', 'note', 'attivo'], 'turni:tr_clienti', 'id', 'cliente'),
    'luogo': (LuogoTrasporti, ['nome', 'tipo', 'indirizzo', 'latitudine', 'longitudine', 'raggio_m', 'orari', 'referente', 'note', 'attivo'], 'turni:tr_luoghi', 'id', 'luogo'),
}
SCHEDA_DI = {'esterno': 'Driver', 'mezzo': 'Mezzi', 'cliente': 'Clienti', 'luogo': 'Luoghi'}


@solo_ufficio
def modulo(request, cosa, pk=None):
    if cosa not in MODULI:
        return redirect('turni:tr_driver')
    modello, campi, torna, chiave, nome = MODULI[cosa]
    obj = get_object_or_404(modello, pk=pk) if pk else None
    Form = forms.modelform_factory(modello, form=_Modulo, fields=campi)
    form = Form(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        salvato = form.save(commit=False)
        salvato.esempio = False
        if cosa == 'mezzo':
            salvato.targa = salvato.targa.upper().replace(' ', '')
        salvato.save()
        messages.success(request, f'{nome.capitalize()} salvato.')
        return redirect(f'{reverse(torna)}?{chiave}={salvato.pk}')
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
