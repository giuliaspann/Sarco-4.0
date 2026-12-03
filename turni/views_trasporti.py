"""Trasporti su PC, step 1 sul modello DOT (richiesta #58, Giulia 02/12/2026): le anagrafiche.

Ogni pagina ha l'elenco a sinistra (ricerca e filtri con i conteggi) e la scheda a destra, come in DOT.
Disegno approvato da Giulia sulla tela «Dashboard Sarco» (Step 1 · Driver, Mezzi, Clienti, Luoghi).
"""

from django import forms
import calendar
from datetime import datetime, timedelta

from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import trasporti as tr
from .models import AutistaEsterno, ClienteTrasporti, Dipendente, LuogoTrasporti, MezzoTrasporto, Notifica, Servizio
from .views_pc import menu_pc, solo_ufficio

# le schede di Trasporti, come il menu di DOT: quelle senza pagina arrivano con i prossimi step
SCHEDE = [('Dashboard', 'turni:tr_dashboard'), ('Pianificazione', 'turni:tr_pianificazione'), ('Driver', 'turni:tr_driver'), ('Mezzi', 'turni:tr_mezzi'),
          ('Clienti', 'turni:tr_clienti'), ('Luoghi', 'turni:tr_luoghi'), ('Servizi', 'turni:tr_servizi')]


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
    'esterno': (AutistaEsterno, ['nome', 'ditta', 'telefono', 'email', 'canale', 'targa_abituale', 'note', 'attivo'], 'turni:tr_driver', 'e', 'autista esterno'),
    'mezzo': (MezzoTrasporto, ['targa', 'tipo', 'marca', 'modello', 'portata_t', 'carica', 'revisione', 'assicurazione', 'compagnia', 'polizza',
                               'tassa', 'codice_gps', 'note', 'attivo'], 'turni:tr_mezzi', 'id', 'mezzo'),
    'cliente': (ClienteTrasporti, ['nome', 'tipo', 'cosa', 'codice_rifiuto', 'fatturazione', 'tariffa', 'email', 'note', 'attivo'], 'turni:tr_clienti', 'id', 'cliente'),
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
                  'mezzo', 'semirimorchio', 'autista', 'autista_esterno', 'imbarco_il', 'sbarco_il', 'numero_fir', 'note']
        widgets = {'data': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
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
