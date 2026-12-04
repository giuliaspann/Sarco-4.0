from datetime import date, timedelta
from itertools import groupby
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from . import accessi, importa, saldi
from .forms import AccessoForm, ImportaForm
from .models import Dipendente, ElementoPulizia, Fascia, FASCE_LAVORATIVE, Postazione, Pulizia, Settimana, Turno
from .pulizie import (ORA_NOTTE, fa_da_rp, promemoria_di, aggiungibili, capi_della_notte, da_convalidare_piazzale, e_resp_piazzale, elemento_da_scelta,
                      genera_pulizie, in_turno_oggi, mezzi_aggiungibili, passa_pulizia, pulizia_generale_in_attesa, resp_piazzale,
                      richiedi_pulizia, salva_foto, scelte_pulizia, turno_attuale, ha_file, voce_notturne)
from .pulizie import squadra as squadra_del_capo  # "squadra" è già la pagina «Con chi lavoro oggi»
from .richieste import extra_per
from .views_messaggi import non_letti_bacheca, non_letti_chat

ORDINE_FASCE = [Fascia.MATTINA, Fascia.GIORNALIERO, Fascia.POMERIGGIO, Fascia.NOTTE, Fascia.ALTRO]


class Accesso(LoginView):
    form_class = AccessoForm
    template_name = 'turni/login.html'
    redirect_authenticated_user = True

    def get_initial(self):
        iniziali = super().get_initial()
        if self.request.GET.get('u'):
            iniziali['username'] = self.request.GET['u'][:150]
        return iniziali


def dipendente_di(request):
    return getattr(request.user, 'dipendente', None)


def e_capoturno(user, giorno):
    """Capo Turno quel giorno (o la notte cominciata ieri). L'ufficio non verifica le pulizie (Giulia, 13/11/2026)."""
    dip = getattr(user, 'dipendente', None)
    return bool(dip) and dip.turni.filter(data__in=[giorno, giorno - timedelta(days=1)], capoturno=True).exists()


def fasce_del_capo(user, giorno):
    """I turni in cui la persona è Capo Turno quel giorno: verifica solo le pulizie di quei turni.
    None = l'ufficio, che le vede tutte."""
    dip = getattr(user, 'dipendente', None)
    fasce = set()
    if dip:
        for f in dip.turni.filter(data=giorno, capoturno=True).values_list('fascia', flat=True):
            fasce.add(Fascia.MATTINA if f == Fascia.ALTRO else f)  # Capo Turno senza fascia: come il 1° turno
    return fasce


def leggi_data(valore, predefinita):
    try:
        return date.fromisoformat(valore)
    except (TypeError, ValueError):
        return predefinita


RUOLI_UFFICIO = ('RESP_TURNI', 'DIREZIONE', 'AMMINIS')


@login_required
def home(request):
    """Per l'operaio: pagina di scorciatoie (un pulsante grande per ogni cosa che può fare).
    HR, direzione e amministrazione hanno la home dell'ufficio (Giulia, 13/11/2026)."""
    dip = dipendente_di(request)
    from .accessi import e_ufficio_dip
    from .views_pc import da_computer, e_ufficio

    # dal computer l'ufficio entra direttamente nella versione desktop; dal telefono resta l'app (richiesta #51)
    if da_computer(request) and e_ufficio(request.user):
        return redirect('turni:pc')
    if e_ufficio_dip(dip):  # anche il Responsabile Impianto (Giulia, 25/11/2026)
        from .views_menu import home_ufficio

        return home_ufficio(request)
    if dip is None:
        from .richieste import e_responsabile

        if e_responsabile(request.user) or request.user.is_staff:
            from .views_menu import home_ufficio

            return home_ufficio(request)  # le 4 funzioni più usate, il resto nel Menu
        return redirect('turni:miei_turni')

    return oggi(request)


@login_required
def oggi(request):
    """Schermata "Oggi": il turno, con chi lavoro, i tasti per aggiungere i dati e i fermi impianto."""
    from .models import FermoImpianto

    dip = dipendente_di(request)
    if dip is None:
        return redirect('turni:home')
    contesto = contesto_oggi(request, dip)
    return render(request, 'turni/oggi.html', {
        **contesto,
        'dip': dip,
        'colleghi_oggi': _colleghi_oggi(contesto['turno_oggi'], dip),
        'fermi_aperti': FermoImpianto.objects.filter(ripartito_il__isnull=True).order_by('fermo_dal'),
        'oggi_data': timezone.localdate(),
        # autisti: il tasto «Trasporti» con i servizi di oggi (Trasporti step 5, Giulia 02/12/2026)
        'trasporti_oggi': __import__('turni.autista', fromlist=['oggi_per']).oggi_per(dip),
    })


def _colleghi_oggi(turno, dip):
    """Fila di "storie" in Oggi: io e chi lavora nella mia stessa fascia, i Capi Turno per primi."""
    if not turno or not turno.lavora:
        return []

    def storia(t, io=False):
        parole = t.dipendente.nome_breve.split()
        return {
            'nome': 'Tu' if io else parole[-1],
            'iniziali': (parole[0][:1] + parole[-1][:1]).upper(),
            'foto': reverse('turni:foto_profilo_img', args=[t.dipendente_id]) + f'?v={t.dipendente.foto.name[-12:]}'
            if t.dipendente.foto else '',
            'capo': t.capoturno,
            'io': io,
        }

    altri = (
        Turno.objects.filter(data=turno.data, fascia=turno.fascia, settimana__pubblicata=True)
        .exclude(dipendente=dip)
        .select_related('dipendente')
    )
    altri = sorted((t for t in altri if t.lavora), key=lambda t: (not t.capoturno, t.dipendente.nome))
    return [storia(turno, io=True)] + [storia(t) for t in altri]


def contesto_oggi(request, dip):
    """Parte alta dell'Area personale: turno di oggi e domani, presa visione, avvisi del giorno."""
    turno = turno_attuale(dip)
    pulizie_da_fare = None
    promemoria = []
    if turno and turno.lavora:
        genera_pulizie(turno)
        pulizie_da_fare = turno.pulizie.exclude(stato__in=[Pulizia.Stato.FATTA, *Pulizia.CHIUSE]).count()
        promemoria = promemoria_di(turno)
    domani = timezone.localdate() + timedelta(days=1)
    da_verificare = pulizie_da_verificare(request.user)
    return {
        'turno_oggi': turno,
        'turno_etichetta': 'Stanotte' if turno and turno.data != timezone.localdate() else 'Oggi',
        'da_vedere': dip.modifiche_turno.filter(vista_il__isnull=True),
        'domani': dip.turni.filter(data=domani, settimana__pubblicata=True).first(),
        'pulizie_da_fare': pulizie_da_fare,
        'promemoria': promemoria,
        'capi_da_completare': capi_da_completare(request.user).filter(dipendente=dip)[:7],
        'mezzi_non_disponibili': __import__('turni.manutenzione', fromlist=['avvisi_per']).avvisi_per(request.user),
        'fasce_capo': FASCE_CAPO,
        'da_verificare': da_verificare,
        # il tasto "Pulizia" conta le mie da fare e, per il Capo Turno, quelle da verificare
        'badge_pulizia': (pulizie_da_fare or 0) + da_verificare,
        'piazzale': _per_resp_piazzale(request.user),
        'vede_analisi': vede_analisi(dip, turno),
    }


def vede_analisi(dip, turno=None):
    """Il tasto "Analisi" per tutti i dipendenti, come Pulizia, Manutenzione e Produzione (Giulia, 12/11/2026)."""
    return dip is not None


def pulizie_da_verificare(utente):
    """Pulizie segnate "fatte" oggi che aspettano l'ok del Capo Turno (0 per chi non è Capo Turno oggi)."""
    oggi = timezone.localdate()
    if not e_capoturno(utente, oggi):
        return 0
    giorno, fasce = oggi, fasce_del_capo(utente, oggi)
    if fasce == set():  # Capo Turno della notte, la mattina dopo
        giorno, fasce = oggi - timedelta(days=1), fasce_del_capo(utente, oggi - timedelta(days=1))
    q = Pulizia.objects.filter(turno__data=giorno, stato=Pulizia.Stato.FATTA, ok_capoturno_il__isnull=True).exclude(
        elemento__convalida=ElementoPulizia.Convalida.PIAZZALE).exclude(elemento__isnull=True, turno__capoturno=True)
    if fasce is not None:
        q = q.filter(turno__fascia__in=fasce)
    return q.count()


def _per_resp_piazzale(utente):
    """Quante cose aspettano il responsabile piazzale (per il tasto in Oggi); None per gli altri."""
    generale = pulizia_generale_in_attesa()
    if not fa_da_rp(utente):
        return None
    senza = sum(1 for c in capi_della_notte() if not c.pulizie.filter(richiesta_da__dipendente__resp_piazzale=True).exists())
    return {'da_fare': (1 if generale else 0) + da_convalidare_piazzale().count() + senza, 'notte_senza': senza}


FASCE_CAPO = [(Fascia.MATTINA, '1° turno'), (Fascia.POMERIGGIO, '2° turno'), (Fascia.NOTTE, 'Notte')]


def capi_da_completare(utente):
    """Turni da Capo Turno senza fascia che questa persona può completare (i suoi, o tutti per l'ufficio)."""
    from .richieste import e_responsabile

    qs = Turno.objects.filter(capoturno=True, fascia=Fascia.ALTRO, data__gte=timezone.localdate() - timedelta(days=1),
                              settimana__pubblicata=True).select_related('dipendente').order_by('data', 'dipendente__nome')
    if utente.is_staff or e_responsabile(utente):
        return qs
    dip = getattr(utente, 'dipendente', None)
    return qs.filter(dipendente=dip) if dip else qs.none()


@login_required
@require_POST
def fascia_capo(request):
    turno = get_object_or_404(capi_da_completare(request.user), pk=request.POST.get('turno'))
    fascia = request.POST.get('fascia')
    if fascia in dict(FASCE_CAPO):
        turno.fascia = fascia
        turno.save(update_fields=['fascia'])
        messages.success(request, f'{turno.dipendente.nome_breve} {turno.data:%d/%m}: Capo Turno {dict(FASCE_CAPO)[fascia]}.')
    dopo = request.POST.get('dopo') or ''
    if not url_has_allowed_host_and_scheme(dopo, allowed_hosts={request.get_host()}):
        dopo = reverse('turni:home')
    return redirect(dopo)


@login_required
def miei_turni(request):
    """Calendario di due settimane (come il file settimanale, più la successiva):
    una sigla colorata per giorno, sotto il dettaglio del giorno scelto."""
    dip = dipendente_di(request)
    if dip is None:
        return render(request, 'turni/nessun_dipendente.html')
    oggi = timezone.localdate()
    giorno = leggi_data(request.GET.get('giorno'), None)
    base = leggi_data(request.GET.get('settimana'), giorno or oggi)
    inizio = base - timedelta(days=base.weekday())
    fine = inizio + timedelta(days=6)  # una settimana per volta: più semplice
    if giorno and inizio <= giorno <= fine:
        scelto = giorno
    else:
        scelto = oggi if inizio <= oggi <= fine else inizio

    turni = {t.data: t for t in dip.turni.filter(data__range=(inizio, fine), settimana__pubblicata=True)}
    lunedi_oggi = oggi - timedelta(days=oggi.weekday())
    from .views_riunioni import riunioni_della_settimana
    riunioni = riunioni_della_settimana(dip, inizio, fine)  # riquadri tipo calendario (Giulia, 10/11)
    fermi = fermi_programmati(inizio, fine)
    settimane = []
    for lun in (inizio,):
        distanza = (lun - lunedi_oggi).days // 7
        quale = {0: 'questa', 1: 'prossima', -1: 'scorsa'}.get(distanza, '')
        nome = f'Settimana {lun.isocalendar()[1]}' + (f' · {quale}' if quale else '')
        giorni = [{'data': lun + timedelta(days=i), 'turno': turni.get(lun + timedelta(days=i)),
                   'riunione': any(timezone.localtime(x.riunione.inizio).date() == lun + timedelta(days=i) for x in riunioni),
                   'fermo': any(f['giorno'] == lun + timedelta(days=i) for f in fermi.get(getattr(turni.get(lun + timedelta(days=i)), 'postazione', None) or '-', []))}
                  for i in range(7)]
        settimane.append({'nome': nome, 'giorni': giorni, 'caricata': any(c['turno'] for c in giorni)})

    turno = turni.get(scelto)
    colleghi = []
    if turno and turno.lavora:
        colleghi = (
            Turno.objects.filter(data=scelto, fascia=turno.fascia, postazione=turno.postazione)
            .exclude(dipendente=dip)
            .select_related('dipendente')
            .order_by('dipendente__nome')
        )
    note = [
        n
        for s in Settimana.objects.filter(lunedi__range=(inizio, fine), pubblicata=True).prefetch_related('note')
        for n in s.note.all()
        if importa.stesso_nome(n.dipendente, dip.nome)
    ]
    return render(
        request,
        'turni/miei_turni.html',
        {
            'dip': dip,
            'inizio': inizio,
            'fine': fine,
            'settimane': settimane,
            'riunioni': riunioni,
            'da_leggere': __import__('turni.views_hr', fromlist=['da_leggere']).da_leggere(dip),
            'oggi': oggi,
            'scelto': scelto,
            'turno': turno,
            'colleghi': colleghi,
            'note': note,
            'prec': inizio - timedelta(days=7),
            'succ': inizio + timedelta(days=7),
            'extra': extra_per(dip),
            'saldo': saldi.residuo(dip),
            **contesto_oggi(request, dip),
            **__import__('turni.views_richieste', fromlist=['contesto_richieste']).contesto_richieste(dip),
            **__import__('turni.views_calendario', fromlist=['contesto']).contesto(request, dip),
        },
    )


ORDINE_GRUPPI = [Postazione.IMP1, Postazione.IMP2, Postazione.METALLI, Postazione.SABBIA, Postazione.ANALISI,
                 Postazione.PIAZZALE, Postazione.PALISTA, Postazione.AUTISTA, Postazione.MANUT,
                 Postazione.SUPERBI, Postazione.MULINO, Postazione.BARROTTI, Postazione.UFFICIO]


def nome_corto(dip):
    """'DI GIROLAMO GIANVITO' -> 'Di Girolamo G.': sta nella colonna stretta del telefono."""
    parole = dip.nome_breve.split()
    return ' '.join(parole[:-1] + [parole[-1][0] + '.']) if len(parole) > 1 else dip.nome_breve


def fermi_programmati(dal, al):
    """{area: [testo]} dei fermi impianto programmati tra dal e al, per mostrarli nei turni."""
    from django.utils.dateformat import format as formatta

    from .models import Comunicazione

    fermi = {}
    for c in Comunicazione.objects.filter(tipo=Comunicazione.Tipo.FERMO, dal__isnull=False, dal__date__lte=al).exclude(al__date__lt=dal):
        inizio, fine = timezone.localtime(c.dal), timezone.localtime(c.al or c.dal)
        fermi.setdefault(c.luogo, []).append({'giorno': inizio.date(),
                                              'testo': f'{formatta(inizio, "D j")} · {inizio:%H:%M}–{fine:%H:%M}'
                                                       + (f' · {c.get_motivo_display().lower()}' if c.motivo else '')})
    return fermi


def cognome_nome(dip):
    """('Di Girolamo', 'Gianvito'): il cognome sopra e il nome sotto nella colonna stretta (Giulia, 11/11)."""
    parole = dip.nome_breve.split()
    return (' '.join(parole[:-1]), parole[-1]) if len(parole) > 1 else (dip.nome_breve, '')


# ruoli e aree come nel Layout Turni (Giulia, 13/11/2026)
ORDINE_RUOLI = ['CT', 'OdL', 'Pal', 'Man', 'An', 'Aut']
ORDINE_SIGLE = ['1T', '2T', 'N', 'G']


def incarichi_di(t):
    """[(area, ruolo)] del turno: «Impianto 1 · Palista + Sabbia - Sarco · Operatore di Linea» con le sigle degli incarichi."""
    sigle = [r for _, r in t.lista_incarichi] if t.incarichi else []
    if t.capoturno and 'CT' not in sigle:
        sigle = ['CT'] + sigle
    aree = [importa.area_attuale(p.split(' · ')[0]) for p in (t.posto or '').split(' + ') if p.strip()]
    if not aree:
        aree = [t.get_postazione_display() if t.postazione else t.descrizione_fascia]
    if not sigle:
        sigle = [t.ruolo or '']
    if t.capoturno and len(aree) < len(sigle):
        aree = [aree[0]] + aree  # il CT sta nella stessa area del suo primo incarico
    return [(aree[min(k, len(aree) - 1)], sigle[k]) for k in range(len(sigle))]


def casella_tutti(t):
    """Come l'anteprima del caricamento: «1T | Imp 1», «1T | Imp 1 | Pal», il CT sempre in fondo."""
    if t is None:
        return {'testo': '–', 'classe': 'vuota', 'titolo': ''}
    if not t.lavora:
        return {'testo': t.sigla_fascia or 'R', 'classe': t.classe_fascia, 'titolo': t.get_fascia_display()}
    inc = incarichi_di(t)
    aree = list(dict.fromkeys(importa.sigla_area(a) for a, _ in inc))  # aree abbreviate (Giulia, 22/11/2026)
    ruoli = [r for _, r in inc if r and r not in ('OdL', 'CT')]
    parti = [t.sigla_fascia or '1T', ' + '.join(aree)] + ruoli + (['CT'] if t.capoturno else [])
    return {'testo': ' · '.join(p for p in parti if p), 'classe': t.classe_fascia, 'titolo': t.posto or t.descrizione}


def griglia_turni(base, mio=None):
    """Turni pubblicati della settimana di `base`, «Per Dipendente» e «Per Area» (usata da telefono e PC)."""
    oggi = timezone.localdate()
    lunedi = base - timedelta(days=base.weekday())
    giorni = [lunedi + timedelta(days=i) for i in range(7)]
    per_dip = {}
    for t in Turno.objects.filter(data__in=giorni, settimana__pubblicata=True, dipendente__attivo=True).select_related('dipendente'):
        per_dip.setdefault(t.dipendente, {})[t.data] = t

    # una casella è «cambiabile» (tocchi e parti per chiedere un cambio) se chi guarda ha un dipendente,
    # il turno non è il suo e il giorno non è già passato (Giulia, 14/11/2026: si parte dalla griglia)
    def cambiabile(d, t, g):
        return bool(mio and d != mio and t is not None and g > oggi)

    righe = [{'nome': d.nome_breve, 'cognome_nome': importa.cognome_e_nome(d.nome), 'io': d == mio, 'dipendente_id': d.pk,
              'caselle': [dict(casella_tutti(turni.get(g)), data=g.isoformat(), cambiabile=cambiabile(d, turni.get(g), g))
                          for g in giorni]}
             for d, turni in sorted(per_dip.items(), key=lambda x: x[0].nome)]

    # Per Area: un blocco per area, dentro per turno e ruolo; una riga per posto, un nome per giorno
    brevi = importa.nomi_brevi([d.nome for d in per_dip])
    posti = {}
    for d, turni in per_dip.items():
        for k, g in enumerate(giorni):
            t = turni.get(g)
            if not t or not t.lavora:
                continue
            sigla = t.sigla_fascia or '1T'
            for area, ruolo in incarichi_di(t):
                chiave = (area, sigla, ruolo or '')
                posti.setdefault(chiave, [[] for _ in giorni])[k].append(
                    {'nome': brevi[d.nome], 'mio': d == mio, 'dip': d.pk, 'data': g.isoformat(),
                     'cambiabile': cambiabile(d, t, g)})
    def ordine_area(area):
        a = area.lower()
        for n, inizio in enumerate(['impianto 1', 'impianto 2', 'granella', 'sabbia', 'piazzale', 'metalli', 'officina', 'laboratorio']):
            if a.startswith(inizio):
                return (n, a)
        return (9, a)
    aree = []
    for (area, sigla, ruolo), giorni_nomi in sorted(posti.items(), key=lambda x: (
            ordine_area(x[0][0]), ORDINE_SIGLE.index(x[0][1]) if x[0][1] in ORDINE_SIGLE else 9,
            ORDINE_RUOLI.index(x[0][2]) if x[0][2] in ORDINE_RUOLI else 9, x[0][2])):
        if not aree or aree[-1]['area'] != area:
            aree.append({'area': area, 'righe': [], 'sigla': importa.sigla_area(area)})
        blocco = aree[-1]
        classe = 'f-capo' if ruolo == 'CT' else Turno(fascia={'1T': Fascia.MATTINA, '2T': Fascia.POMERIGGIO, 'N': Fascia.NOTTE,
                                                             'G': Fascia.GIORNALIERO}.get(sigla, Fascia.MATTINA)).classe_fascia
        classe_turno = Turno(fascia={'1T': Fascia.MATTINA, '2T': Fascia.POMERIGGIO, 'N': Fascia.NOTTE,
                                     'G': Fascia.GIORNALIERO}.get(sigla, Fascia.MATTINA)).classe_fascia
        for n in range(max(len(x) for x in giorni_nomi)):
            prima = not blocco['righe'] or blocco['righe'][-1]['turno'] != sigla
            vuota = lambda g: {'nome': '–', 'mio': False, 'dip': None, 'data': g.isoformat(), 'cambiabile': False}
            blocco['righe'].append({'turno': sigla, 'ruolo': ruolo, 'classe': classe, 'classe_turno': classe_turno, 'prima': prima,
                                    'nomi': [x[n] if n < len(x) else vuota(giorni[k]) for k, x in enumerate(giorni_nomi)]})
    for blocco in aree:
        blocco['quante_area'] = len(blocco['righe'])
        for k, r in enumerate(blocco['righe']):
            if r['prima']:
                n = 1
                while k + n < len(blocco['righe']) and not blocco['righe'][k + n]['prima']:
                    n += 1
                r['quante'] = n
    # la colonna di oggi ha un riquadro verde (Giulia, 01/12/2026: si evidenzia il giorno, non il singolo turno)
    indice_oggi = giorni.index(oggi) if oggi in giorni else None
    return {'righe': righe, 'aree': aree, 'giorni': giorni, 'oggi': oggi, 'indice_oggi': indice_oggi, 'lunedi': lunedi,
            'prec': lunedi - timedelta(days=7), 'succ': lunedi + timedelta(days=7)}


@login_required
def settimana_tutti(request):
    """Turni di tutti come l'anteprima del caricamento turni (Giulia, 13/11/2026): «Per Dipendente» in ordine
    alfabetico con turno, area e ruolo in ogni casella; «Per Area» come il Layout Turni. Frecce per la settimana."""
    mio = dipendente_di(request)
    g = griglia_turni(leggi_data(request.GET.get('settimana'), timezone.localdate()), mio)
    vista = 'area' if request.GET.get('vista') == 'area' else 'dipendente'
    return render(request, 'turni/settimana_tutti.html', dict(g, vista=vista, mio=mio))


@login_required
def squadra(request):
    oggi = timezone.localdate()
    giorno = leggi_data(request.GET.get('giorno'), oggi)
    turni = list(
        Turno.objects.filter(data=giorno, settimana__pubblicata=True)
        .select_related('dipendente')
        .order_by('dipendente__nome')
    )
    lavorano = [t for t in turni if t.lavora]
    gruppi = []
    # i Capi Turno stanno nel riquadro dell'impianto in cui lavorano (in azzurro); se nel file manca il turno
    # (es. "CAPO T. - Imp. 1") finiscono nel 1° turno finché non lo indicano
    posto = {p: i for i, p in enumerate(ORDINE_GRUPPI)}
    fascia_di = lambda t: Fascia.MATTINA if t.fascia == Fascia.ALTRO else t.fascia
    for fascia in ORDINE_FASCE[:-1]:
        della_fascia = sorted(
            (t for t in lavorano if fascia_di(t) == fascia),
            key=lambda t: (t.postazione == '', posto.get(t.postazione, 99), not t.capoturno, t.dipendente.nome),
        )
        if della_fascia:
            sottogruppi = [
                (k, list(v)) for k, v in groupby(della_fascia, key=lambda t: t.get_postazione_display() or 'Senza postazione')
            ]
            gruppi.append((Fascia(fascia).label, sottogruppi))
    assenti = [t for t in turni if not t.lavora]
    return render(
        request,
        'turni/squadra.html',
        {
            'giorno': giorno,
            'oggi': giorno == oggi,
            'gruppi': gruppi,
            'assenti': assenti,
            'prec': giorno - timedelta(days=1),
            'succ': giorno + timedelta(days=1),
            'mio': dipendente_di(request),
        },
    )


# ---------------------------------------------------------------- pulizie


def _menu_pulizia_senza_turno(request):
    """Pagina Pulizia per chi oggi non è in turno (ufficio, riposo, senza scheda): gli stessi tasti di tutti
    (Calendario, In corso adesso, Richiedi pulizia, Pulizia straordinaria), più quelli del suo ruolo (Giulia, 24/11/2026)."""
    from .pulizie import puo_richiedere
    from .views_programma import puo_programmare

    oggi = timezone.localdate()
    return render(request, 'turni/pulizia.html', {
        'turno': None, 'resp_piazzale': fa_da_rp(request.user), 'puo_richiedere': puo_richiedere(request.user),
        'puo_programmare': puo_programmare(request.user, 'pulizia'),
        'e_capo': e_capoturno(request.user, oggi), 'da_verificare': pulizie_da_verificare(request.user)})


@login_required
def pulizie(request, turno_id=None):
    dip = dipendente_di(request)
    if dip is None and turno_id is None and not request.GET.get('fai'):
        # tutti vedono tutti i tasti (Giulia, 24/11/2026), anche chi non ha la scheda dipendente
        return _menu_pulizia_senza_turno(request)
    if dip is None:
        return render(request, 'turni/nessun_dipendente.html')
    if turno_id is None:
        turno = turno_attuale(dip)
    else:
        turno = get_object_or_404(Turno, pk=turno_id, dipendente=dip)
    oggi = timezone.localdate()
    recenti = dip.turni.filter(data__range=(oggi - timedelta(days=2), oggi), fascia__in=FASCE_LAVORATIVE).order_by('-data')

    # "Richiedi pulizia" funziona anche per chi oggi non è in turno (es. il Capo Turno a casa o l'ufficio)
    if request.GET.get('fai') == 'richiedi' and not request.GET.get('squadra'):
        resto = request.GET.copy()
        resto.pop('fai')
        return redirect(reverse('turni:richiedi_pulizia') + ('?' + resto.urlencode() if resto else ''))
    if request.GET.get('fai') == 'richiedi' or request.POST.get('azione') == 'richiedi':
        # "Assegna pulizie": il Capo Turno sceglie tra chi lavora nel suo turno
        alla_squadra = bool(request.GET.get('squadra') or request.POST.get('squadra')) and turno and turno.capoturno
        from .pulizie import puo_richiedere

        if not alla_squadra and not puo_richiedere(request.user):
            raise PermissionDenied
        colleghi = squadra_del_capo(turno) if alla_squadra else in_turno_oggi(escluso=dip)
        if request.method == 'POST':
            t = next((c for c in colleghi if str(c.pk) == request.POST.get('turno')), None)
            # dove e cosa: dalla scelta guidata, oppure solo scritti nel commento
            el = elemento_da_scelta(request.POST.get('cosa') or request.POST.get('elemento'))
            if alla_squadra and not request.POST.get('controllo'):
                # il Capo Turno assegna solo il controllo (es. vagli zig-zag) quando manca il manutentore
                return redirect(reverse('turni:pulizie') + '?fai=richiedi&squadra=1')
            if alla_squadra and request.POST.get('controllo'):
                # il controllo del promemoria (es. vagli zig-zag), solo se oggi tocca al turno del Capo Turno
                el = next((a['elemento'] for a in promemoria_di(turno) if str(a['elemento'].pk) == request.POST.get('controllo')
                           and not a['controllo']), None)
                if el is None:
                    messages.error(request, 'Controllo già assegnato.')
                    return redirect(reverse('turni:pulizie') + '?fai=richiedi&squadra=1')
            if not t:
                messages.error(request, 'Scegli a chi chiedere la pulizia.')
            else:
                try:
                    richiedi_pulizia(request.user, t, el, request.POST.get('nota', ''))
                except ValueError as e:
                    messages.error(request, str(e))
                else:
                    messages.success(request, f'Pulizia {"assegnata" if alla_squadra else "chiesta"} a {t.dipendente.nome_breve}.')
                    if request.POST.get('torna') == 'piazzale':
                        return redirect('turni:pulizie_piazzale')
                    return redirect('turni:home' if alla_squadra else 'turni:pulizie')
        return render(request, 'turni/pulizie_richiedi.html', {
            'colleghi': colleghi, 'luoghi': scelte_pulizia(), 'alla_squadra': alla_squadra,
            'scelto': request.GET.get('turno', ''), 'nota': request.GET.get('nota', '')[:300], 'torna': request.GET.get('torna', ''),
            'controlli': [a for a in promemoria_di(turno) if not a['controllo']] if alla_squadra else []})

    if turno is None or not turno.lavora:
        return _menu_pulizia_senza_turno(request)

    if request.method == 'POST':
        azione = request.POST.get('azione')
        if azione == 'pin_tutti':
            senza = list(Dipendente.objects.filter(attivo=True, utente__isnull=True).order_by('nome'))
            if not senza:
                messages.info(request, 'Tutti i dipendenti attivi hanno già un accesso.')
                return redirect('turni:dipendenti')
            return _consegna_credenziali(request, senza)
        if azione == 'libera':
            # "Aggiungi pulizia": foto prima e dopo, e dove/cosa scritti nel commento
            nota = (request.POST.get('nota') or '').strip()
            if not nota:
                messages.error(request, 'Scrivi dove e cosa hai pulito.')
                return redirect(reverse('turni:pulizie_turno', args=[turno.pk]) + '?fai=libera')
            p = Pulizia(turno=turno, elemento=None, aggiunta_da_operaio=True, nota=nota[:300])
            if not _foto_pulizia(request, p):
                return redirect(reverse('turni:pulizie_turno', args=[turno.pk]) + '?fai=libera')
            p.stato, p.fatta_il = Pulizia.Stato.FATTA, timezone.now()
            if turno.capoturno:
                # le pulizie del Capo Turno non aspettano nessuno: vanno subito in archivio
                p.stato, p.verificata_da, p.verificata_il = Pulizia.Stato.VERIFICATA, request.user, timezone.now()
            p.save()
            messages.success(request, 'Pulizia salvata in archivio.' if turno.capoturno else 'Pulizia inviata al Capo Turno.')
            return redirect('turni:pulizie')
        if azione == 'notturne' and turno.capoturno and turno.fascia == Fascia.NOTTE:
            from .pulizie import assegna_notturne

            try:
                p = assegna_notturne(request.user, turno)
            except ValueError as e:
                messages.error(request, str(e))
                return redirect('turni:pulizie')
            messages.success(request, 'Generiche Notturne registrate: affidale agli OdL e confermale a fine turno.')
            return redirect('turni:pulizia_voce', p.pk)
        if azione == 'aggiungi':
            elemento = get_object_or_404(mezzi_aggiungibili(turno), pk=request.POST.get('elemento'))
            Pulizia.objects.get_or_create(turno=turno, elemento=elemento, defaults={'aggiunta_da_operaio': True})
        elif azione == 'aggiuntiva':
            # pulizia in più, fatta di propria iniziativa: entra già come fatta, con le foto
            elemento = elemento_da_scelta(request.POST.get('cosa') or request.POST.get('elemento'))
            if not elemento or turno.pulizie.filter(elemento=elemento).exists():
                messages.error(request, 'Scegli dove e cosa hai pulito (non una pulizia già nella tua lista).')
                return redirect(reverse('turni:pulizie_turno', args=[turno.pk]) + '?fai=aggiuntiva')
            p = Pulizia(turno=turno, elemento=elemento, aggiunta_da_operaio=True)
            if not _foto_pulizia(request, p):
                return redirect(reverse('turni:pulizie_turno', args=[turno.pk]) + '?fai=aggiuntiva')
            p.nota = request.POST.get('nota', '')[:300]
            p.stato, p.fatta_il = Pulizia.Stato.FATTA, timezone.now()
            p.save()
            messages.success(request, f'Pulizia aggiuntiva completata: {elemento.nome}.')
        else:
            p = get_object_or_404(turno.pulizie, pk=request.POST.get('pulizia'))
            from . import foto_anticipo

            foto_anticipo.aggiungi_alla_richiesta(request, p)  # foto già mandate appena scelte (Giulia, 01/12/2026)
            if p.stato in Pulizia.CHIUSE:
                messages.info(request, 'Questa pulizia è già stata verificata.')
            elif azione == 'rimuovi' and p.aggiunta_da_operaio and p.stato == Pulizia.Stato.DA_FARE:
                p.delete()
            elif azione == 'impedita':
                # «Non si può fare» (e «Non effettuata» dall'avviso): nota e foto obbligatorie, il motivo si scrive nella nota (Giulia, 22/11/2026)
                torna = reverse('turni:pulizie_turno', args=[turno.pk]) + f'?fai=impedimento&voce={p.pk}'
                nota = request.POST.get('nota', '').strip()
                if not request.FILES.getlist('foto') or not nota:
                    messages.error(request, 'Servono la nota e la foto che mostra il motivo.')
                    return redirect(torna)
                if not _foto_pulizia(request, p, motivo=True):
                    return redirect(torna)
                p.nota = nota[:300]
                p.stato, p.fatta_il = Pulizia.Stato.IMPEDITA, timezone.now()
                p.save()
                from .pulizie import avvisa_non_eseguibile

                avvisa_non_eseguibile(request.user, p)
                messages.success(request, f'Segnalato: {p.titolo}. Il Capo Turno e il responsabile piazzale sono stati avvisati.')
            elif azione == 'fatta':
                torna = reverse('turni:pulizie_turno', args=[turno.pk]) + f'?fai=assegnata&voce={p.pk}' + ('&da=oggi' if request.POST.get('da') == 'oggi' else '')
                el = p.elemento
                manca = ''
                if not p.disponibile:
                    manca = f'{p.titolo} si fa dalle {timezone.localtime(p.da_quando):%H:%M}.'
                elif el and el.modo == ElementoPulizia.Modo.PULIZIA_FOTO and not (
                        (request.FILES.getlist('foto_prima') or ha_file(p, 'PRIMA')) and (request.FILES.getlist('foto') or ha_file(p, 'DOPO'))):
                    manca = 'Servono la foto prima e la foto dopo.'
                elif el and el.modo == ElementoPulizia.Modo.CONTROLLO_FOTO and not request.FILES.getlist('foto'):
                    manca = 'Serve la foto del controllo.'
                elif el and el.modo == ElementoPulizia.Modo.FOTO_DOPO and not (request.FILES.getlist('foto') or ha_file(p, 'DOPO')):
                    manca = 'Serve la foto dopo la pulizia.'
                if manca:
                    messages.error(request, manca)
                    return redirect(torna)
                if not _foto_pulizia(request, p):
                    return redirect(torna)
                p.nota = request.POST.get('nota', '')[:300] or p.nota
                p.stato = Pulizia.Stato.FATTA
                p.fatta_il = timezone.now()
                p.ok_capoturno_da, p.ok_capoturno_il = None, None  # rifatta: si ricomincia dal Capo Turno
                if el and el.convalida == ElementoPulizia.Convalida.NESSUNA:
                    # i controlli di fine turno non aspettano nessuno: vanno subito in archivio
                    p.stato, p.verificata_il = Pulizia.Stato.VERIFICATA, timezone.now()
                p.save()
                if (el and el.convalida == ElementoPulizia.Convalida.PIAZZALE) or (not el and turno.capoturno):
                    from . import manutenzione as mn

                    mn.avvisa(resp_piazzale(), request.user, f'✅ {el.tasto or p.titolo} · {dip.nome_breve}', 'Da convalidare',
                              reverse('turni:convalida_rp', args=[p.pk]), tipo='pulizia_rp', oggetto_id=p.pk)
                    messages.success(request, f'{p.titolo}: inviato al responsabile piazzale.')
                else:
                    messages.success(request, f'{"Controllo fatto" if el and el.controllo else "Pulizia completata"}: {p.titolo}.')
            elif azione == 'problema' and p.elemento_id and p.elemento.controllo:
                # controllo con un problema (es. la pala): nota obbligatoria; avvisa Capo Turno e manutenzione.
                # Se il controllo è legato a una macchina (es. i vagli zig-zag) diventa una segnalazione di guasto, con la foto.
                from . import manutenzione as mn

                torna = reverse('turni:pulizie_turno', args=[turno.pk]) + f'?fai=assegnata&voce={p.pk}' + ('&da=oggi' if request.POST.get('da') == 'oggi' else '')
                nota = request.POST.get('nota', '').strip()
                macchina = p.elemento.macchina
                if not nota or (macchina and not request.FILES.getlist('foto')):
                    messages.error(request, 'Scrivi qual è il problema' + (' e fai la foto.' if macchina else '.'))
                    return redirect(torna)
                if macchina:
                    try:
                        mn.segnala(request.user, macchina, f'{p.titolo}: {nota}', False,
                                   next(f for f in request.FILES.getlist('foto') if not (f.content_type or '').startswith('video/')))
                    except Exception:
                        messages.error(request, 'La foto non si legge: riprova a scattarla.')
                        return redirect(torna)
                    for f in request.FILES.getlist('foto'):
                        f.seek(0)
                if not _foto_pulizia(request, p, motivo=True):
                    return redirect(torna)
                p.nota, p.stato, p.fatta_il = f'Problema: {nota}'[:300], Pulizia.Stato.IMPEDITA, timezone.now()
                p.save()
                if not macchina:
                    mn.avvisa(mn.capiturno_oggi() + mn.responsabili(), request.user, f'⚠️ {p.titolo} · {dip.nome_breve}', nota,
                              reverse('turni:capoturno'))
                messages.success(request, f'Problema segnalato: {p.titolo}' + (' (inviato alla manutenzione).' if macchina else '.'))
            elif azione == 'passa' and turno.capoturno and p.stato == Pulizia.Stato.DA_FARE:
                t = next((c for c in squadra_del_capo(turno) if str(c.pk) == request.POST.get('a')), None)
                if not t:
                    messages.error(request, 'Scegli a chi passarla.')
                    return redirect(reverse('turni:pulizie_turno', args=[turno.pk]) + f'?fai=assegnata&voce={p.pk}')
                try:
                    passa_pulizia(request.user, p, t)
                except ValueError as e:
                    messages.error(request, str(e))
                else:
                    messages.success(request, f'{p.titolo}: passata a {t.dipendente.nome_breve}.')
                return redirect('turni:pulizie')
        if azione not in ('aggiungi', 'aggiuntiva', 'passa', 'rimuovi') and request.POST.get('pulizia'):
            from . import foto_anticipo

            fatta = Pulizia.objects.filter(pk=request.POST.get('pulizia')).exclude(stato__in=[Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA]).first()
            if fatta:
                foto_anticipo.usate(request, fatta)
        # aperta dal promemoria in Oggi (es. controllo vagli zig-zag): si torna a Oggi
        if request.POST.get('da') == 'oggi':
            return redirect('turni:home')
        return redirect('turni:pulizie_turno', turno.pk)

    if request.GET.get('fai') == 'libera':
        return render(request, 'turni/pulizia_aggiungi.html', {'turno': turno})
    if not request.GET.get('fai'):
        # pagina "Pulizia": i due tasti, e sopra le pulizie ancora da fare (chieste dai colleghi, da rifare
        # o assegnate dalle regole di "Mezzi e zone", se ce ne sono)
        genera_pulizie(turno)
        richieste = turno.pulizie.filter(stato__in=[Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA])
        from .pulizie import puo_richiedere

        return render(request, 'turni/pulizia.html', {
            'turno': turno, 'richieste': richieste.select_related('elemento', 'richiesta_da__dipendente'),
            'usa_telefono': __import__('turni.pulizie', fromlist=['usa_telefono']).usa_telefono(turno),
            'resp_piazzale': fa_da_rp(request.user), 'puo_richiedere': puo_richiedere(request.user),
            'puo_programmare': __import__('turni.views_programma', fromlist=['puo_programmare']).puo_programmare(request.user, 'pulizia'),
            'e_capo': e_capoturno(request.user, timezone.localdate()), 'da_verificare': pulizie_da_verificare(request.user),
            'puo_notturne': __import__('turni.pulizie', fromlist=['scrive_notturne']).scrive_notturne(request.user)
                            and not e_resp_piazzale(request.user)})

    genera_pulizie(turno)
    voci = list(turno.pulizie.select_related('elemento', 'richiesta_da__dipendente'))
    da_fare = [v for v in voci if v.stato in (Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA)]
    contesto = {
        'turno': turno,
        'voci': voci,
        'da_fare': da_fare,
        'fatte': sum(v.stato in (Pulizia.Stato.FATTA, *Pulizia.CHIUSE) for v in voci),
        'completate': [v for v in voci if v.stato in (Pulizia.Stato.FATTA, *Pulizia.CHIUSE, Pulizia.Stato.IMPEDITA)],
        'recenti': recenti,
        'fai': request.GET.get('fai'),
        'da': request.GET.get('da', ''),
    }
    if contesto['fai'] in ('assegnata', 'impedimento'):
        scelta = next((v for v in da_fare if str(v.pk) == request.GET.get('voce')), None)
        if scelta is None and len(da_fare) == 1:
            scelta = da_fare[0]  # una sola pulizia assegnata: si va dritti al modulo
        contesto['voce'] = scelta
        # il Capo Turno può passare a un operatore le pulizie che gli arrivano (es. dal responsabile piazzale, la notte)
        if scelta and turno.capoturno and scelta.richiesta_da_id and scelta.stato == Pulizia.Stato.DA_FARE:
            contesto['squadra'] = squadra_del_capo(turno)
    elif contesto['fai'] == 'aggiuntiva':
        contesto['luoghi'] = scelte_pulizia(escludi=turno.pulizie.values_list('elemento_id', flat=True))
    return render(request, 'turni/pulizie.html', contesto)


def _foto_pulizia(request, p, motivo=False):
    """Salva le foto e i video prima e dopo (più di uno per volta, file del 21/11/2026).
    motivo=True: i file del campo «foto» sono quelli del motivo (non si può fare, problema).
    False (con il messaggio) se un file non si legge."""
    from .pulizie import salva_file

    for campo, momento in (('foto_prima', 'PRIMA'), ('foto', 'MOTIVO' if motivo else 'DOPO')):
        files = request.FILES.getlist(campo)
        if files:
            try:
                salva_file(p, files, momento)
            except ValueError as e:
                messages.error(request, f'{str(e)[:1].upper()}{str(e)[1:]}.' if 'troppo grande' in str(e) else 'Una foto non si legge: riprova a scattarla.')
                return False
            except Exception:
                messages.error(request, 'Una foto non si legge: riprova a scattarla.')
                return False
    return True


@login_required
def capoturno(request):
    oggi = timezone.localdate()
    giorno = leggi_data(request.GET.get('giorno'), oggi)
    if not e_capoturno(request.user, giorno):
        raise PermissionDenied
    mie_fasce = fasce_del_capo(request.user, giorno)
    if mie_fasce == set() and 'giorno' not in request.GET:
        # Capo Turno della notte, la mattina dopo: la sua verifica è sul giorno in cui è iniziato il turno
        ieri = giorno - timedelta(days=1)
        if fasce_del_capo(request.user, ieri):
            return redirect(f'{request.path}?giorno={ieri.isoformat()}')

    if request.method == 'POST':
        p = get_object_or_404(Pulizia, pk=request.POST.get('pulizia'), turno__data=giorno)
        if mie_fasce is not None and p.turno.fascia not in mie_fasce:
            messages.error(request, 'Puoi verificare solo le pulizie del turno in cui sei Capo Turno.')
        elif p.turno.dipendente.utente_id == request.user.pk and not request.user.is_staff:
            messages.error(request, 'Le tue pulizie le verifica un altro Capo Turno.')
        elif p.elemento_id and p.elemento.convalida == ElementoPulizia.Convalida.PIAZZALE and not fa_da_rp(request.user):
            messages.error(request, 'Questa la convalida il responsabile piazzale.')
        elif (request.POST.get('azione') == 'verifica' and p.elemento_id
              and p.elemento.convalida == ElementoPulizia.Convalida.CT_RP):
            # primo passaggio: l'ok del Capo Turno, poi la convalida il responsabile piazzale
            p.ok_capoturno_da, p.ok_capoturno_il = request.user, timezone.now()
            p.nota_verifica = request.POST.get('nota', '')[:300]
            p.save()
            from . import manutenzione as mn

            mn.avvisa(resp_piazzale(), request.user, f'✅ {p.titolo} · {p.turno.dipendente.nome_breve}',
                      'Ok del Capo Turno: da convalidare', reverse('turni:convalida_rp', args=[p.pk]), tipo='pulizia_rp', oggetto_id=p.pk)
            messages.success(request, f'{p.titolo}: ok, inviata al responsabile piazzale.')
        else:
            ok = request.POST.get('azione') == 'verifica'
            p.ok_capoturno_da, p.ok_capoturno_il = None, None
            p.stato = Pulizia.Stato.VERIFICATA if ok else Pulizia.Stato.SEGNALATA
            p.verificata_da = request.user
            p.verificata_il = timezone.now()
            p.nota_verifica = request.POST.get('nota', '')[:300]
            p.save()
            if not ok:
                from .pulizie import avvisa_da_rifare

                avvisa_da_rifare(request.user, p)
        return redirect(f"{request.path}?giorno={giorno.isoformat()}#d{p.turno_id}")

    del_giorno = Turno.objects.filter(data=giorno, fascia__in=FASCE_LAVORATIVE if mie_fasce is None else mie_fasce)
    for t in del_giorno:
        genera_pulizie(t)
    turni = list(
        del_giorno.select_related('dipendente')
        .prefetch_related('pulizie__elemento')
        .annotate(
            n_voci=Count('pulizie'),
            n_fatte=Count('pulizie', filter=Q(pulizie__stato__in=[Pulizia.Stato.FATTA, *Pulizia.CHIUSE])),
            n_da_verificare=Count('pulizie', filter=Q(pulizie__stato=Pulizia.Stato.FATTA, pulizie__ok_capoturno_il__isnull=True) & ~Q(
                pulizie__elemento__convalida=ElementoPulizia.Convalida.PIAZZALE)),
        )
    )
    fascia = request.GET.get('fascia', '')
    if fascia:
        turni = [t for t in turni if t.fascia == fascia]
    if mie_fasce is not None:
        turni = [t for t in turni if t.n_voci]  # al Capo Turno solo chi ha pulizie da seguire
    turni.sort(key=lambda t: (-t.n_da_verificare, ORDINE_FASCE.index(t.fascia), t.dipendente.nome))
    from .models import AvvisoAssenza

    # Verifica · proposta B (Giulia, 11/11): divisa per stato, «Approva» e «Da rifare» subito sulle pulizie da verificare
    da_verificare, al_responsabile, da_fare, fatte = [], [], [], []
    for t in turni:
        for p in t.pulizie.all():
            if p.elemento_id and p.elemento.promemoria:
                continue
            if p.stato in Pulizia.CHIUSE:
                fatte.append(p)
            elif p.stato == Pulizia.Stato.DA_FARE:
                da_fare.append(p)
            elif __import__('turni.piano_pulizie', fromlist=['va_al_rp']).va_al_rp(p):
                al_responsabile.append(p)
            else:
                da_verificare.append(p)  # fatte, da rifare o non eseguibili: decide il Capo Turno
    promemoria = {}
    promemoria_q = Pulizia.objects.filter(turno__data=giorno, elemento__promemoria=True)
    if mie_fasce is not None:
        promemoria_q = promemoria_q.filter(turno__fascia__in=mie_fasce)
    for p in promemoria_q.select_related('elemento', 'turno__dipendente'):
        promemoria.setdefault((p.elemento.nome, timezone.localtime(p.da_quando), p.turno.get_fascia_display()), []).append(p)
    return render(
        request,
        'turni/capoturno.html',
        {
            'promemoria': [(n, quando, fascia, voci) for (n, quando, fascia), voci in sorted(promemoria.items(), key=lambda x: x[0][1])],
            'avvisi': AvvisoAssenza.objects.filter(data=giorno, annullato_il__isnull=True).select_related('dipendente'),
            'giorno': giorno,
            'turni': turni,
            'da_verificare': da_verificare, 'al_responsabile': al_responsabile, 'da_fare': da_fare, 'fatte': fatte,
            'fascia': fascia,
            # sigle come nel calendario, così la barra sta su una riga; il Capo Turno vede solo il suo turno (niente barra)
            'fasce': [
                (f, Turno.SIGLE[f], Turno(fascia=f).classe_fascia)
                for f in (Fascia.MATTINA, Fascia.POMERIGGIO, Fascia.NOTTE, Fascia.GIORNALIERO)
            ] if mie_fasce is None else [],
            'mio_turno': ' e '.join(Fascia(f).label for f in ORDINE_FASCE if f in (mie_fasce or ())),
            'non_capo': mie_fasce == set(),
            'prec': giorno - timedelta(days=1),
            'succ': giorno + timedelta(days=1),
        },
    )


@login_required
def richiedi_pulizia_vista(request):
    """«Richiedi pulizia», tasto unico per tutti (Giulia, 01/12/2026): 1) area e cosa, 2) giorno, turno e durata
    (fino al turno intero = pulizia straordinaria), 3) a chi, con la foto. RI e RP la assegnano subito;
    gli altri la mandano al RP, che conferma se è da fare."""
    from .models import DURATE_PULIZIA, Luogo, Straordinaria
    from .pulizie import (LUOGHI_PULIZIA, assegna_subito, chiedi_al_rp, e_resp_impianto, in_turno,
                          puo_richiedere)
    from .views_manutenzione import ICONE_LUOGHI

    if not puo_richiedere(request.user):
        raise PermissionDenied
    dati = request.POST if request.method == 'POST' else request.GET
    area = dati.get('area') if dati.get('area') in LUOGHI_PULIZIA else ''
    nota = (dati.get('nota') or '').strip()[:250]
    giorno = leggi_data(dati.get('giorno'), None)
    # come in «Turni di tutti»: sigla colorata, ore sotto
    fasce = [(Fascia.MATTINA, '1T', '06–14', 'f-mattina'), (Fascia.POMERIGGIO, '2T', '14–22', 'f-pomeriggio'),
             (Fascia.NOTTE, 'N', '22–06', 'f-notte'), (Fascia.GIORNALIERO, 'G', '08–17', 'f-giorno')]
    fascia = dati.get('fascia') if dati.get('fascia') in [f[0] for f in fasce] else ''
    durate = [(str(m), testo) for m, testo in DURATE_PULIZIA]
    durata = dati.get('durata') if dati.get('durata') in [d[0] for d in durate] else ''
    oggi = timezone.localdate()
    if giorno and giorno < oggi:
        giorno = None
    torna = dati.get('torna', '')
    subito = e_resp_piazzale(request.user) or e_resp_impianto(request.user)  # RI e RP: senza conferma
    passo = 3 if (area and nota and giorno and fascia and durata) else 2 if (area and nota) else 1
    if dati.get('cambia') == '1':
        passo = 1
    elif passo == 1 and request.GET.get('avanti'):
        messages.error(request, "Scegli l'area e scrivi cosa va pulito.")
    elif passo == 2 and request.GET.get('avanti') == '2':
        messages.error(request, 'Scegli giorno, turno e durata.')
    contesto = {'area': area, 'nota': nota, 'giorno': giorno, 'fascia': fascia, 'durata': durata, 'torna': torna,
                'oggi': oggi, 'fasce': fasce, 'durate': durate, 'subito': subito, 'passo': passo,
                'aree': [(v, Luogo(v).label, ICONE_LUOGHI.get(v, '📍')) for v in LUOGHI_PULIZIA]}
    if area:
        contesto['nome_area'] = Luogo(area).label
        contesto['icona_area'] = ICONE_LUOGHI.get(area, '📍')
    if durata:
        contesto['nome_durata'] = dict(durate)[durata]
    if passo == 3:
        vicini, altri = in_turno(giorno, fascia, area)
        io = getattr(dipendente_di(request), 'pk', None)
        tutti = [t for t in vicini + altri if t.dipendente_id != io or t.capoturno]
        capo = next((t for t in vicini if t.capoturno), None) or next((t for t in altri if t.capoturno), None)
        if request.method == 'POST':
            t = next((x for x in tutti if str(x.pk) == request.POST.get('turno')), None)
            foto = request.FILES.get('foto')
            if not t:
                messages.error(request, 'Scegli a chi assegnarla.')
            else:
                try:
                    if subito:
                        assegna_subito(request.user, t, area, nota, int(durata), foto)
                    else:
                        tipo = Straordinaria.Tipo.STRAORDINARIA if durata == '0' else Straordinaria.Tipo.RICHIESTA
                        chiedi_al_rp(request.user, tipo, area, giorno, fascia, nota, foto, int(durata), t)
                except Exception:
                    messages.error(request, 'La foto non si legge: riprova a scattarla.')
                else:
                    if subito:
                        messages.success(request, f'Pulizia assegnata a {t.dipendente.nome_breve} · {giorno:%d/%m} {Fascia(fascia).label}.')
                        if torna == 'piazzale':
                            return redirect('turni:pulizie_piazzale')
                        return redirect('turni:pulizie')
                    messages.success(request, 'Richiesta mandata al Responsabile Piazzale: se conferma che è da fare, arriva a '
                                              f'{t.dipendente.nome_breve}.')
                    return redirect(reverse('turni:richieste_pulizia') + '?vista=mie')
        contesto.update({'capo': capo, 'vicini': [t for t in vicini if t in tutti and t != capo],
                         'altri': [t for t in altri if t in tutti and t != capo], 'scelto': dati.get('turno', '')})
    elif passo == 2:
        # la settimana tutta in una riga, da lunedì; si va avanti di settimana in settimana
        lunedi = leggi_data(dati.get('settimana'), None) or giorno or oggi
        lunedi -= timedelta(days=lunedi.weekday())
        questo = oggi - timedelta(days=oggi.weekday())
        lunedi = max(lunedi, questo)
        contesto.update({'giorni': [lunedi + timedelta(days=i) for i in range(7)], 'lunedi': lunedi,
                         'prec': lunedi - timedelta(days=7) if lunedi > questo else None, 'succ': lunedi + timedelta(days=7)})
    return render(request, 'turni/richiedi_pulizia.html', contesto)


@login_required
def pulizie_piazzale(request):
    """Responsabile piazzale: pulizie della notte ai Capi Turno (entro le 17), convalida del piazzale,
    pulizia generale dell'Impianto 2 ogni 2 settimane."""
    from .models import PuliziaGenerale

    if not fa_da_rp(request.user):
        raise PermissionDenied
    generale = None  # la pulizia generale dell'Impianto 2 non c'è più nel file delle regole (21/11/2026)
    if request.method == 'POST':
        azione = request.POST.get('azione')
        if azione == 'notturne':
            from .pulizie import assegna_notturne

            capo = next((c for c in capi_della_notte() if str(c.pk) == request.POST.get('turno')), None)
            if capo is None:
                messages.error(request, 'Scegli il Capo Turno del Notturno.')
            else:
                try:
                    assegna_notturne(request.user, capo, request.POST.get('nota', ''))
                except ValueError as e:
                    messages.error(request, str(e))
                else:
                    messages.success(request, f'Generiche Notturne assegnate a {capo.dipendente.nome_breve}.')
            return redirect('turni:pulizie_piazzale')
        if azione in ('generale_si', 'generale_no') and generale:
            generale.esito = PuliziaGenerale.Esito.DA_FARE if azione == 'generale_si' else PuliziaGenerale.Esito.NON_NECESSARIA
            generale.deciso_da, generale.deciso_il = request.user, timezone.now()
            generale.save()
            if azione == 'generale_si':
                return redirect(reverse('turni:richiedi_pulizia') + '?' + urlencode(
                    {'area': 'IMP2', 'torna': 'piazzale', 'nota': 'Pulizia generale Impianto 2'}))
            messages.success(request, 'Pulizia generale non necessaria: te la richiedo tra 2 settimane.')
        elif azione in ('convalida', 'parziale', 'nonidonea'):
            risposta = _esito_rp(request, azione)
            if risposta:
                return risposta
        return redirect('turni:pulizie_piazzale')

    capi = capi_della_notte()
    notturne = voce_notturne()
    for c in capi:
        c.ricevute = list(c.pulizie.filter(richiesta_da__dipendente__resp_piazzale=True))
        c.ha_notturne = bool(notturne and c.pulizie.filter(elemento=notturne).exists())
    adesso = timezone.localtime()
    return render(request, 'turni/pulizie_piazzale.html', {
        'generale': generale,
        'ultima_generale': PuliziaGenerale.objects.exclude(esito='').first(),
        'capi': capi,
        'ora_notte': ORA_NOTTE, 'rp_vero': e_resp_piazzale(request.user),
        'notte_mandate': __import__('turni.models', fromlist=['VoceNotturna']).VoceNotturna.objects.filter(
            giorno=timezone.localdate(), pulizia__isnull=False).count(),
        'in_ritardo': adesso.hour >= ORA_NOTTE and any(not c.ricevute for c in capi),
        'da_convalidare': _con_foto(da_convalidare_piazzale()),
        'da_approvare': __import__('turni.models', fromlist=['Straordinaria']).Straordinaria.objects.filter(stato='ATTESA')
        .select_related('chiesta_da__dipendente').order_by('giorno', 'chiesta_il'),
    })


def _con_foto(pulizie):
    from .pulizie import foto_di

    pulizie = list(pulizie)
    for p in pulizie:
        p.foto_rp = foto_di(p)
        p.video_rp = [a for a in p.allegati.all() if a.video]
    return pulizie


def _esito_rp(request, azione):
    """I tre tasti del responsabile piazzale (Giulia, 03/12/2026): Convalida, Convalida parzialmente, Non idonea."""
    from .pulizie import esito_rp

    p = get_object_or_404(da_convalidare_piazzale(), pk=request.POST.get('pulizia'))
    segni = {k: request.POST.get(f'nota_{k}', '') for k in request.POST.getlist('segno')}
    try:
        esito_rp(request.user, p, azione, request.POST.get('nota', ''), segni)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect(reverse('turni:convalida_rp', args=[p.pk]) + f'?fai={azione}')
    messages.success(request, f'{p.titolo}: {p.get_stato_display().lower()}.')
    return None


@login_required
def convalida_rp(request, pk):
    """Una pulizia da convalidare, aperta dalla notifica: foto e i tre tasti (proposta A scelta da Giulia il 03/12/2026)."""
    if not fa_da_rp(request.user):
        raise PermissionDenied
    if request.method == 'POST':
        risposta = _esito_rp(request, request.POST.get('azione'))
        return risposta or redirect('turni:pulizie_piazzale')
    p = da_convalidare_piazzale().filter(pk=pk).first()
    if p is None:
        p = get_object_or_404(Pulizia, pk=pk)
        messages.info(request, f'{p.titolo}: {p.get_stato_display().lower()}, non aspetta più la convalida.')
        return redirect('turni:pulizie_piazzale')
    _con_foto([p])
    return render(request, 'turni/convalida_rp.html', {'p': p, 'fai': request.GET.get('fai', '')})


@login_required
def archivio(request):
    """Un solo posto per gli archivi: pulizie, manutenzione, produzione, analisi, fermi impianto.
    Solo i tasti degli storici, niente foto in alto (Giulia, 13/11/2026)."""
    return render(request, 'turni/archivio.html')


@login_required
def archivio_pulizie(request):
    """Pulizie approvate dal Capo Turno: giorno -> turno -> impianto -> foto e commenti."""
    oggi = timezone.localdate()
    approvate = Pulizia.objects.filter(stato__in=Pulizia.CHIUSE).select_related('turno__dipendente', 'elemento')
    giorno = leggi_data(request.GET.get('giorno'), None)
    fascia = request.GET.get('fascia', '')
    posto = request.GET.get('posto', '')
    contesto = {'giorno': giorno, 'fascia': fascia, 'posto': posto}
    if not giorno and (request.user.is_staff or fa_da_rp(request.user)):
        from .models import ArchivioPulizie

        fatte = {a.lunedi: a for a in ArchivioPulizie.objects.all()[:20]}
        questo = oggi - timedelta(days=oggi.weekday())
        contesto['settimane'] = [(questo - timedelta(days=7 * k), fatte.get(questo - timedelta(days=7 * k))) for k in range(1, 7)]
    if not giorno:
        dal = oggi - timedelta(days=30)
        conta = approvate.filter(turno__data__gte=dal).values('turno__data').annotate(n=Count('id')).order_by('-turno__data')
        contesto['giorni'] = [(r['turno__data'], r['n']) for r in conta]
    else:
        del_giorno = approvate.filter(turno__data=giorno)
        fascia_di = lambda t: Fascia.MATTINA if t.fascia == Fascia.ALTRO else t.fascia
        if not fascia:
            capi = {fascia_di(t): t.dipendente.nome_breve for t in Turno.objects.filter(data=giorno, capoturno=True).select_related('dipendente')}
            conta = {}
            for p in del_giorno:
                conta[fascia_di(p.turno)] = conta.get(fascia_di(p.turno), 0) + 1
            contesto['fasce'] = [(f, Turno.SIGLE[f], Turno(fascia=f).classe_fascia, Fascia(f).label, conta[f], capi.get(f))
                                 for f in ORDINE_FASCE if f in conta]
        else:
            della_fascia = [p for p in del_giorno if fascia_di(p.turno) == fascia]
            contesto['nome_fascia'] = Fascia(fascia).label if fascia in Fascia.values else fascia
            if not posto:
                conta = {}
                for p in della_fascia:
                    conta[p.turno.postazione] = conta.get(p.turno.postazione, 0) + 1
                ordine = {x: i for i, x in enumerate(ORDINE_GRUPPI)}
                contesto['posti'] = sorted(((k, Postazione(k).label if k else 'Senza postazione', n) for k, n in conta.items()),
                                           key=lambda x: ordine.get(x[0], 99))
            else:
                contesto['nome_posto'] = Postazione(posto).label if posto in Postazione.values else 'Senza postazione'
                contesto['pulizie'] = sorted((p for p in della_fascia if p.turno.postazione == posto), key=lambda p: p.fatta_il or p.verificata_il)
    return render(request, 'turni/archivio_pulizie.html', contesto)


@login_required
def foto(request, pulizia_id):
    p = get_object_or_404(Pulizia.objects.select_related('turno__dipendente'), pk=pulizia_id)
    proprietario = p.turno.dipendente.utente_id == request.user.pk
    # le pulizie approvate stanno nell'archivio: le foto le vedono tutti i dipendenti
    in_archivio = p.stato in Pulizia.CHIUSE and (dipendente_di(request) or request.user.is_staff)
    from .views_pc import e_ufficio

    if not (proprietario or in_archivio or e_capoturno(request.user, p.turno.data) or p.richiesta_da_id == request.user.pk
            or fa_da_rp(request.user) or request.user.is_staff or e_ufficio(request.user)):
        raise PermissionDenied
    f = {'prima': p.foto_prima, 'richiesta': p.foto_richiesta}.get(request.GET.get('quale'), p.foto)
    if not f:
        raise Http404
    return FileResponse(f.open('rb'), content_type='image/jpeg')


@login_required
def allegato_pulizia(request, pk):
    """Le foto e i video in più di una pulizia: li vede chi vede le foto della pulizia."""
    from .models import AllegatoPulizia

    a = get_object_or_404(AllegatoPulizia.objects.select_related('pulizia__turno__dipendente'), pk=pk)
    p = a.pulizia
    in_archivio = p.stato in Pulizia.CHIUSE and (dipendente_di(request) or request.user.is_staff)
    if not (p.turno.dipendente.utente_id == request.user.pk or in_archivio or e_capoturno(request.user, p.turno.data)
            or p.richiesta_da_id == request.user.pk or fa_da_rp(request.user) or request.user.is_staff):
        raise PermissionDenied
    tipo = a.tipo_file or ('video/mp4' if a.video else 'image/jpeg')
    rng = request.META.get('HTTP_RANGE', '')
    if a.video and rng.startswith('bytes='):
        # i video su iPhone partono solo se il server risponde a pezzi (Range)
        from django.http import HttpResponse

        totale = a.file.size
        inizio_s, _, fine_s = rng[6:].split(',')[0].partition('-')
        try:
            if inizio_s:
                inizio = int(inizio_s)
                fine = min(int(fine_s), totale - 1) if fine_s else totale - 1
            else:
                inizio, fine = max(totale - int(fine_s), 0), totale - 1
        except ValueError:
            inizio, fine = 0, totale - 1
        if inizio >= totale or inizio > fine:
            r = HttpResponse(status=416)
            r['Content-Range'] = f'bytes */{totale}'
            return r
        with a.file.open('rb') as f:
            f.seek(inizio)
            dati = f.read(fine - inizio + 1)
        r = HttpResponse(dati, status=206, content_type=tipo)
        r['Content-Range'] = f'bytes {inizio}-{fine}/{totale}'
        r['Accept-Ranges'] = 'bytes'
        r['Content-Length'] = str(len(dati))
        return r
    r = FileResponse(a.file.open('rb'), content_type=tipo)
    r['Accept-Ranges'] = 'bytes'
    return r


# ---------------------------------------------------------------- foto profilo


@login_required
@require_POST
def foto_profilo(request):
    """Il dipendente carica la foto del suo cerchietto: ritagliata quadrata, 400 px, JPEG."""
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps

    from .pulizie import MAX_FOTO

    dip = dipendente_di(request)
    torna = 'turni:miei_turni' if dip else 'turni:profilo'
    file = request.FILES.get('foto')
    try:
        if not file or file.size > MAX_FOTO:
            raise ValueError
        img = ImageOps.fit(ImageOps.exif_transpose(Image.open(file)).convert('RGB'), (400, 400))
        buf = BytesIO()
        img.save(buf, 'JPEG', quality=82, optimize=True)
    except Exception:
        messages.error(request, "Non riesco a leggere questa foto: scattane una nuova o scegline un'altra (JPG o PNG).")
        return redirect(torna)
    if dip is None:
        from .models import FotoUtente

        dove, _ = FotoUtente.objects.get_or_create(utente=request.user, defaults={'foto': ''})
        nome = f'utente-{request.user.pk}.jpg'
    else:
        dove, nome = dip, f'profilo-{dip.pk}.jpg'
    vecchia = dove.foto.name
    dove.foto.save(nome, ContentFile(buf.getvalue()), save=True)
    if vecchia and vecchia != dove.foto.name:
        dove.foto.storage.delete(vecchia)
    messages.success(request, 'Foto profilo aggiornata.')
    return redirect(torna)


@login_required
def foto_utente_img(request, utente_id):
    """La foto profilo dell'ufficio: la vedono i colleghi e l'ufficio."""
    from .models import FotoUtente

    if not (dipendente_di(request) or request.user.is_staff):
        raise PermissionDenied
    f = get_object_or_404(FotoUtente, utente_id=utente_id)
    if not f.foto:
        raise Http404
    return FileResponse(f.foto.open('rb'), content_type='image/jpeg')


@login_required
def foto_profilo_img(request, dip_id):
    """Le foto profilo le vedono i colleghi e l'ufficio, non chi è fuori dall'app."""
    if not (dipendente_di(request) or request.user.is_staff):
        raise PermissionDenied
    dip = get_object_or_404(Dipendente, pk=dip_id)
    if not dip.foto:
        raise Http404
    return FileResponse(dip.foto.open('rb'), content_type='image/jpeg')


# ---------------------------------------------------------------- ufficio


def avvisa_modifiche(settimana, modifiche):
    """Notifica a tutti che i turni sono cambiati; a chi è toccato, il dettaglio e la richiesta di presa visione."""
    from . import push

    per_persona = {}
    for m in modifiche:
        per_persona.setdefault(m.dipendente, []).append(m)
    interessati = set()
    for dip, righe in per_persona.items():
        if dip.utente_id:
            interessati.add(dip.utente_id)
            testo = '; '.join(f'{m.data:%d/%m} {m.dopo}' for m in righe[:3])
            push.invia([dip.utente_id], 'Il tuo turno è cambiato', f'{testo}. Apri e premi "Presa visione".', '/turni/')
    altri = Dipendente.objects.filter(attivo=True, utente__isnull=False).exclude(utente_id__in=interessati)
    push.invia(altri.values_list('utente_id', flat=True), 'Turni aggiornati', f'Nuova versione dei turni ({settimana}).', '/turni/settimana/')


def avvisa_settimana_nuova(settimana, utente=None):
    """Settimana caricata per la prima volta: notifica a tutti, sul telefono e nel centro notifiche (Giulia, 04/12/2026)."""
    from . import push

    dal, al = settimana.lunedi, settimana.lunedi + timedelta(days=6)
    tutti = Dipendente.objects.filter(attivo=True, utente__isnull=False).values_list('utente_id', flat=True)
    push.invia(tutti, 'Turni della settimana', f'Sono online i turni dal {dal:%d/%m} al {al:%d/%m}.',
               f'/turni/settimana/?settimana={dal.isoformat()}', mittente=utente)


@login_required
@require_POST
def presa_visione(request):
    from .models import ModificaTurno

    dip = dipendente_di(request)
    if dip:
        ModificaTurno.objects.filter(dipendente=dip, vista_il__isnull=True).update(vista_il=timezone.now())
        messages.success(request, 'Grazie, presa visione registrata.')
    return redirect('turni:messaggi')


@staff_member_required
def importa_turni(request):
    if request.method == 'POST':
        form = ImportaForm(request.POST, request.FILES)
        if form.is_valid():
            f = form.cleaned_data['file']
            # prima la data nel nome del file («Turni 2026-11-23.xlsx»), poi quella scritta nel file (22/11/2026)
            dal_nome, dal_file = importa.lunedi_da_nome_file(f.name), importa.lunedi_dal_file(f)
            lunedi = form.cleaned_data['lunedi'] or dal_nome or dal_file
            if lunedi is None:
                form.add_error('lunedi', 'Dal nome del file non capisco la settimana: indica il lunedì.')
            else:
                lunedi -= timedelta(days=lunedi.weekday())
                try:
                    letta = importa.leggi_file(f, lunedi)
                except Exception as e:
                    form.add_error('file', f'Non riesco a leggere il file: {e}')
                else:
                    if dal_nome and dal_file and dal_file - timedelta(days=dal_file.weekday()) != lunedi:
                        letta.avvisi.insert(0, f'Il nome del file dice la settimana del {lunedi:%d/%m/%Y}, ma nel file c\'è il lunedì '
                                               f'{dal_file:%d/%m/%Y}: ho usato la data del nome. Correggi la cella gialla del «Layout Turni».')
                    request.session['import_turni'] = importa.in_sessione(letta)
                    request.session['import_nome_file'] = f.name
                    # la competenza per le macchine ottiche (colonna MO dell'Elenco) segue anche il file della settimana (23/11/2026)
                    try:
                        f.seek(0)
                        request.session['import_mo'] = importa.leggi_elenco_dipendenti(f)
                    except Exception:
                        request.session.pop('import_mo', None)
                    return redirect('turni:anteprima')
    else:
        form = ImportaForm()
    from .models import ModificaTurno

    settimane = Settimana.objects.annotate(n=Count('turni__dipendente', distinct=True))[:8]
    modifiche = ModificaTurno.objects.filter(creata_il__gte=timezone.now() - timedelta(days=14)).select_related('dipendente').order_by('vista_il', '-creata_il')[:60]
    return render(request, 'turni/ufficio_importa.html', {'form': form, 'settimane': settimane, 'modifiche': modifiche})


@staff_member_required
def anteprima(request):
    dati = request.session.get('import_turni')
    if not dati:
        return redirect('turni:importa')
    letta = importa.da_sessione(dati)
    if request.method == 'POST':
        from .models import ModificaTurno

        ultima = ModificaTurno.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
        gia_caricata = Settimana.objects.filter(lunedi=letta.lunedi).exists()
        settimana, nuovi, mantenuti = importa.salva_settimana(
            letta, request.user, request.session.get('import_nome_file', '')
        )
        modifiche = ModificaTurno.objects.filter(pk__gt=ultima).select_related('dipendente')
        if not gia_caricata:
            avvisa_settimana_nuova(settimana, request.user)
        elif modifiche:
            avvisa_modifiche(settimana, modifiche)
            messages.info(request, (lambda n: f'Turni cambiati a {n} persona: deve dare la presa visione.' if n == 1 else f'Turni cambiati a {n} persone: devono dare la presa visione.')(len({m.dipendente_id for m in modifiche})))
        del request.session['import_turni']
        # l'elenco dipendenti si prende dal file turni (Giulia, 25/11/2026): chi è nell'Elenco e manca nell'app
        # viene aggiunto, e la competenza macchine ottiche segue la colonna MO
        elenco = [tuple(v) for v in request.session.pop('import_mo', None) or []]
        n_mo = importa.aggiorna_mo(elenco)
        dall_elenco, _ = importa.aggiorna_elenco_dipendenti(elenco)
        nuovi = list(nuovi) + [d.nome for d in dall_elenco]
        messages.success(request, f'Turni caricati: {settimana}.' + (f' Aggiornata la competenza macchine ottiche di {n_mo} persone.' if n_mo else ''))
        if nuovi:
            messages.info(request, f'Nuovi dipendenti: {", ".join(nuovi)}. Ricorda di creare il loro PIN.')
        if mantenuti:
            messages.warning(
                request, "Tenuti i cambi e le ferie approvati nell'app, diversi dal file: " + '; '.join(mantenuti)
            )
        return redirect('turni:importa')

    esistenti = list(Dipendente.objects.all())
    # "Per Dipendente": come la "Vista Dipendenti" dell'Excel, in ordine alfabetico, una sigla per casella
    righe = []
    for r in sorted(letta.righe, key=lambda r: r.nome):
        trovato = importa.trova_dipendente(r.nome, esistenti)
        caselle = []
        for c in r.turni:
            t = Turno(fascia=c.fascia, postazione=c.postazione, capoturno=c.capoturno, codice=c.codice)
            caselle.append({'testo': sigla_app(c, t), 'classe': t.classe_fascia, 'titolo': c.posto or c.codice})
        righe.append({'nome': r.nome, 'cognome_nome': importa.cognome_e_nome(r.nome), 'nuovo': trovato is None,
                      'come': trovato.nome if trovato and trovato.nome != r.nome else '', 'caselle': caselle})
    # "Per Area": le righe del foglio "Layout Turni", con il turno scritto una volta per blocco
    aree = []
    for riga in letta.layout:
        blocco = aree[-1] if aree and aree[-1]['area'] == riga['area'] else None
        if blocco is None:
            blocco = {'area': riga['area'], 'righe': []}
            aree.append(blocco)
        prima = not blocco['righe'] or blocco['righe'][-1]['turno'] != riga['turno']
        capo = riga['ruolo'].upper() == 'CT' and riga['fascia'] in Turno.SIGLE_CAPO
        classe = 'f-capo' if capo else Turno(fascia=riga['fascia']).classe_fascia
        blocco['righe'].append({**riga, 'classe': classe, 'prima': prima,
                                'classe_turno': Turno(fascia=riga['fascia']).classe_fascia})
    for blocco in aree:
        for i, riga in enumerate(blocco['righe']):
            if riga['prima']:
                n = 1
                while i + n < len(blocco['righe']) and not blocco['righe'][i + n]['prima']:
                    n += 1
                riga['quante'] = n
    vista = 'area' if request.GET.get('vista') == 'area' and aree else 'dipendente'
    giorni = [letta.lunedi + timedelta(days=i) for i in range(7)]
    return render(
        request,
        'turni/ufficio_anteprima.html',
        {
            'letta': letta,
            'righe': righe,
            'aree': aree,
            'vista': vista,
            'giorni': giorni,
            'domenica': giorni[-1],
            'esiste': Settimana.objects.filter(lunedi=letta.lunedi).exists(),
        },
    )


def sigla_app(c, t):
    """La casella dell'anteprima: prima il turno, poi area e incarichi, il Capo Turno sempre in fondo
    (deciso con Giulia): "1T | Imp 1", "1T | Imp 1 | CT", "N | Imp 1 | Pal | CT", "R"."""
    if not t.lavora:
        return t.sigla_fascia or 'R'
    testo = c.sigla or c.codice or t.descrizione
    if not c.capoturno:
        return testo
    parti = [p.strip() for p in testo.replace('|', '·').split('·')]
    if len(parti) == 3:  # "N | Imp 1 | CT + Pal": il CT esce dagli incarichi e va in fondo
        resto = [x.strip() for x in parti[2].split('+') if x.strip().upper() != 'CT']
        parti = parti[:2] + ([' + '.join(resto)] if resto else [])
    return ' · '.join(parti + ['CT'])


# Calendario inventato per far vedere l'app a chi non ha turni (es. un dipendente fittizio):
# due settimane con tutti i tipi di turno, così compaiono tutti i colori.
TURNI_PROVA = [
    ('1T- Imp. 1', '1T- Imp. 1', 'RIP', '2T-Imp. 2', '2T-Imp. 2', 'CAPO T. 1T - Imp. 1', 'RIP'),
    ('N/palista', 'N/palista', 'RIP', 'G-Analisi', 'FERIE', 'FERIE', 'RIP'),
]


def genera_turni_prova(dip, capo=False):
    """capo=True: Capo Turno del 1° turno all'Impianto 1 ogni giorno, per provare la verifica delle pulizie."""
    oggi = timezone.localdate()
    lunedi = oggi - timedelta(days=oggi.weekday())
    if capo:
        for n in range(2):
            inizio = lunedi + timedelta(days=7 * n)
            settimana, _ = Settimana.objects.get_or_create(lunedi=inizio, defaults={'file_originale': 'turni di prova'})
            for i in range(7):
                Turno.objects.update_or_create(
                    dipendente=dip, data=inizio + timedelta(days=i),
                    defaults={'settimana': settimana, 'codice': '1T · Impianto 1 · Capo Turno', 'fascia': Fascia.MATTINA,
                              'postazione': Postazione.IMP1, 'capoturno': True, 'ruolo': 'CT',
                              'posto': 'Impianto 1 · Capo Turno', 'incarichi': 'IMP1/CT', 'nota_modifica': 'Turno di prova'},
                )
        return
    for n, codici in enumerate(TURNI_PROVA):
        inizio = lunedi + timedelta(days=7 * n)
        settimana, _ = Settimana.objects.get_or_create(lunedi=inizio, defaults={'file_originale': 'turni di prova'})
        for i, codice in enumerate(codici):
            c = importa.interpreta_codice(codice)
            Turno.objects.update_or_create(
                dipendente=dip,
                data=inizio + timedelta(days=i),
                defaults={
                    'settimana': settimana,
                    'codice': c.codice,
                    'fascia': c.fascia,
                    'postazione': c.postazione,
                    'capoturno': c.capoturno,
                    'nota_modifica': 'Turno di prova',
                },
            )


@staff_member_required
def dipendenti(request):
    if request.method == 'POST':
        azione = request.POST.get('azione')
        if azione == 'pin_tutti':
            senza = list(Dipendente.objects.filter(attivo=True, utente__isnull=True).order_by('nome'))
            if not senza:
                messages.info(request, 'Tutti i dipendenti attivi hanno già un accesso.')
                return redirect('turni:dipendenti')
            return _consegna_credenziali(request, senza)
        if azione == 'sblocca':
            # chi ha sbagliato troppe volte il PIN rientra subito (prova operaio, errore 3)
            from .sicurezza import sblocca_tutti

            n = sblocca_tutti()
            messages.success(request, 'Accessi sbloccati: ora si può rientrare.' if n else "Non c'era nessun accesso bloccato.")
            return redirect('turni:dipendenti')
        if azione == 'aggiungi':
            nome = ' '.join((request.POST.get('nome') or '').split()).upper()
            if len(nome) < 3:
                messages.error(request, 'Scrivi cognome e nome.')
            elif Dipendente.objects.filter(nome=nome).exists():
                messages.error(request, f"{nome.title()} è già nell'elenco.")
            else:
                simile = importa.trova_dipendente(nome, list(Dipendente.objects.all()))
                dip = Dipendente.objects.create(nome=nome)
                messages.success(request, f'{dip.nome_breve} aggiunto. Ora puoi creare il suo accesso.')
                if simile:
                    messages.warning(request, f'Attenzione: assomiglia a {simile.nome_breve}. Se è la stessa persona, elimina il doppione.')
            return redirect('turni:dipendenti')

        dip = get_object_or_404(Dipendente, pk=request.POST.get('dipendente'))
        if azione == 'mansione':
            from .models import Mansione

            scelte = [m for m in request.POST.getlist('mansione') if m in Mansione.values]
            if scelte:
                dip.mansione = ','.join(scelte)
                dip.save(update_fields=['mansione'])
                messages.success(request, f'{dip.nome_breve}: {dip.mansioni_display.lower()}.')
            else:
                messages.error(request, 'Serve almeno una mansione.')
            return redirect('turni:dipendenti')
        if azione in ('turni_prova', 'turni_prova_capo'):
            if dip.turni.exists():
                messages.error(request, f'{dip.nome_breve} ha già dei turni: i turni di prova servono solo a chi non ne ha.')
            else:
                genera_turni_prova(dip, capo=azione == 'turni_prova_capo')
                messages.success(request, f'Turni di prova creati per {dip.nome_breve} (questa settimana e la prossima).')
            return redirect('turni:dipendenti')
        if azione == 'elimina':
            nome, utente = dip.nome_breve, dip.utente
            dip.delete()  # con lui spariscono turni, pulizie e richieste
            if utente and not (utente.is_staff or utente.is_superuser):
                utente.delete()
            messages.success(request, f'{nome} eliminato.')
            return redirect('turni:dipendenti')
        if azione == 'pin':
            return _consegna_credenziali(request, [dip])
        elif azione == 'attivo':
            dip.attivo = not dip.attivo
            dip.save(update_fields=['attivo'])
            if dip.utente:
                dip.utente.is_active = dip.attivo
                dip.utente.save(update_fields=['is_active'])
        return redirect('turni:dipendenti')
    elenco = Dipendente.objects.select_related('utente').annotate(n_turni=Count('turni')).order_by('-attivo', 'nome')
    from .models import Mansione

    return render(
        request,
        'turni/ufficio_dipendenti.html',
        {
            'elenco': elenco,
            'mansioni': Mansione.choices,
            'senza_accesso': Dipendente.objects.filter(attivo=True, utente__isnull=True).count(),
            'email_ok': accessi.email_configurata(),
            'bloccati': __import__('turni.sicurezza', fromlist=['bloccati_ora']).bloccati_ora(),
        },
    )


def _indirizzo_app(request):
    return request.build_absolute_uri(reverse('turni:login'))


def _consegna_credenziali(request, dipendenti):
    """Genera i PIN, li manda all'ufficio turni e mostra le tessere UNA volta sola."""
    credenziali = []
    for dip in dipendenti:
        username, pin = accessi.crea_credenziali(dip)
        credenziali.append({'nome': dip.nome_breve, 'username': username, 'pin': pin})
    inviata = accessi.invia_all_ufficio(credenziali, _indirizzo_app(request))
    request.session['credenziali'] = {'elenco': credenziali, 'email': inviata}
    return redirect('turni:credenziali')


@staff_member_required
def credenziali(request):
    """Tessere stampabili: nome, nome utente, PIN e QR che apre l'app con il nome già scritto.
    I PIN non sono salvati da nessuna parte: ricaricando la pagina spariscono."""
    dati = request.session.pop('credenziali', None)
    if not dati:
        return redirect('turni:dipendenti')
    base = _indirizzo_app(request)
    for c in dati['elenco']:
        c['link'] = f"{base}?u={c['username']}"
        c['qr'] = accessi.qr_svg(c['link'])
    risposta = render(
        request,
        'turni/ufficio_credenziali.html',
        {'credenziali': dati['elenco'], 'email_inviata': dati['email'], 'email_ok': accessi.email_configurata(),
         'ufficio_email': getattr(settings, 'UFFICIO_TURNI_EMAIL', '')},
    )
    risposta['Cache-Control'] = 'no-store'  # il browser non deve conservare la pagina con i PIN
    return risposta


# ---------------------------------------------------------------- app installabile


def manifest(request):
    from django.http import JsonResponse
    from django.templatetags.static import static

    return JsonResponse(
        {
            'name': 'Sarco WS',
            'short_name': 'Sarco WS',
            'start_url': '/turni/',
            'scope': '/',
            'display': 'standalone',
            'background_color': '#00384f',
            'theme_color': '#00384f',
            # logo Sarco su fondo blu; la versione «tonda» ha più margine per le icone rotonde di Android
            'icons': [
                {'src': static('turni/app-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
                {'src': static('turni/app-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
                {'src': static('turni/app-tonda-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'maskable'},
                {'src': static('turni/app-tonda-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
            ],
        },
        content_type='application/manifest+json',
    )


SERVICE_WORKER = """
// Rende l'app installabile, mostra un avviso senza rete e le notifiche push.
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => self.clients.claim());
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data.json(); } catch (err) { d = { titolo: 'Sarco WS', testo: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(d.titolo || 'Sarco WS', {
    body: d.testo || '', icon: '/static/turni/app-192.png', badge: '/static/turni/app-192.png',
    data: { url: d.url || '/turni/' },
  }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/turni/';
  e.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then(finestre => {
    for (const f of finestre) { if ('focus' in f) { f.navigate(url); return f.focus(); } }
    return clients.openWindow(url);
  }));
});
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    '<meta name=viewport content="width=device-width"><body style="font-family:sans-serif;padding:2rem">'
    + '<h2>Nessuna connessione</h2><p>Riprova quando torna la rete.</p>',
    {headers: {'Content-Type': 'text/html; charset=utf-8'}})));
});
"""


def service_worker(request):
    return HttpResponse(SERVICE_WORKER, content_type='application/javascript')


@login_required
def archivio_analisi(request):
    """Archivio delle analisi: ora è la schermata dei filtri (Giulia, 10/11)."""
    return redirect('turni:archivio_cerca', 'analisi')
    from itertools import groupby  # noqa: vecchia pagina per giorno, non più usata

    from .models import AnalisiProdotto

    da = timezone.localdate() - timedelta(days=60)
    analisi = AnalisiProdotto.objects.filter(data__gte=da).order_by('-data', '-pk')
    giorni = [(g, list(r)) for g, r in groupby(analisi, key=lambda a: a.data)]
    return render(request, 'turni/archivio_analisi.html', {'giorni': giorni})



@login_required
def vedi(request):
    """PDF e foto dentro l'app, con il tasto indietro (Giulia, 13/11/2026): aperti da soli, sul telefono
    l'app a tutto schermo non ha modo di tornare indietro e bisognava chiuderla."""
    from urllib.parse import urlsplit

    u = request.GET.get('u', '')
    parti = urlsplit(u)
    if parti.scheme or parti.netloc or not parti.path.startswith('/turni/') or '//' in parti.path:
        raise Http404
    pdf = parti.path.endswith('/pdf/') or request.GET.get('tipo') == 'pdf'
    indietro = request.META.get('HTTP_REFERER', '')
    rif = urlsplit(indietro)
    if rif.netloc != request.get_host() or not rif.path.startswith('/turni/') or rif.path == request.path:
        indietro = reverse('turni:home')
    return render(request, 'turni/vedi.html', {'u': u, 'pdf': pdf, 'indietro': indietro, 'video': request.GET.get('tipo') == 'video',
                                               'nome': request.GET.get('nome', '')[:120]})


@login_required
def vedi_in_chat(request):
    """«Invia in chat» dalla pagina della foto o del PDF (Giulia, 21/11/2026): si sceglie la chat, si scrive un messaggio
    se si vuole, e il file arriva nella chat dell'app. Il file si legge con la stessa vista (e gli stessi permessi)
    che lo mostra nella pagina «vedi»."""
    import copy
    import os
    from urllib.parse import urlsplit

    from django.core.files.base import ContentFile
    from django.http import QueryDict
    from django.urls import Resolver404, resolve

    from . import push
    from .models import MessaggioChat
    from .views_messaggi import _url_chat, avvisa_menzioni, chat_visibili, destinatari, nome_di

    dati = request.POST if request.method == 'POST' else request.GET
    u = dati.get('u', '')
    parti = urlsplit(u)
    if parti.scheme or parti.netloc or not parti.path.startswith('/turni/') or '//' in parti.path:
        raise Http404
    pdf = parti.path.endswith('/pdf/') or dati.get('tipo') == 'pdf'
    nome = (dati.get('nome') or '')[:120]
    chats = list(chat_visibili(request.user).order_by('ordine', 'nome'))
    torna = reverse('turni:vedi') + '?' + urlencode({k: v for k, v in (('u', u), ('tipo', 'pdf' if pdf else ''), ('nome', nome)) if v})
    if request.method == 'POST':
        chat = next((c for c in chats if str(c.pk) == request.POST.get('chat')), None)
        if chat is None:
            messages.error(request, 'Scegli la chat.')
            return redirect(request.get_full_path())
        try:
            corrispondenza = resolve(parti.path)
            r2 = copy.copy(request)
            r2.method, r2.GET = 'GET', QueryDict(parti.query)
            risposta = corrispondenza.func(r2, *corrispondenza.args, **corrispondenza.kwargs)
        except (Resolver404, Http404, PermissionDenied):
            raise Http404
        if risposta.status_code != 200:
            raise Http404
        contenuto = b''.join(risposta.streaming_content) if risposta.streaming else risposta.content
        tipo = risposta.get('Content-Type', '')
        m = MessaggioChat(chat=chat, autore=request.user, testo=(request.POST.get('testo') or '').strip()[:1000])
        try:
            if tipo.startswith('image/'):
                from .manutenzione import comprimi_foto

                m.foto.save('chat.jpg', comprimi_foto(ContentFile(contenuto, name='foto.jpg')), save=False)
            elif pdf or tipo == 'application/pdf':
                file_nome = (os.path.basename(nome) or 'documento').replace('/', '-')
                if not file_nome.lower().endswith('.pdf'):
                    file_nome += '.pdf'
                m.documento.save(file_nome, ContentFile(contenuto), save=False)
                m.documento_nome = file_nome[:200]
            else:
                messages.error(request, 'Questo file non si può mandare in chat.')
                return redirect(torna)
        except (ValueError, OSError):
            messages.error(request, 'Non riesco a leggere questo file.')
            return redirect(torna)
        m.save()
        push.invia(destinatari(request.user, chat), f'{chat.nome} · {nome_di(request.user)}',
                   m.testo or ('Foto' if m.foto else f'Documento: {m.documento_nome}'), _url_chat(chat), notifica=False)
        avvisa_menzioni(m, request.user)
        messages.success(request, f'Inviata nella chat «{chat.nome}».')
        return redirect(_url_chat(chat) + '#fondo')
    return render(request, 'turni/vedi_chat.html', {'u': u, 'pdf': pdf, 'nome': nome, 'chats': chats, 'torna': torna})


def archivio_pulizie_settimana(request):
    """Lo zip della settimana delle pulizie (Excel + foto e video). Lo scarica l'ufficio dal tasto in Archivio → Pulizie,
    oppure lo script settimanale del PC dell'ufficio con la chiave ARCHIVIO_TOKEN (intestazione «X-Archivio-Token»)."""
    import hmac

    from django.conf import settings
    from django.http import HttpResponseForbidden

    from .archivio_settimanale import crea_zip
    from .models import ArchivioPulizie

    token = request.headers.get('X-Archivio-Token', '')
    con_chiave = bool(settings.ARCHIVIO_TOKEN) and hmac.compare_digest(token, settings.ARCHIVIO_TOKEN)
    if not con_chiave and not (request.user.is_authenticated and (request.user.is_staff or e_resp_piazzale(request.user))):
        if not request.user.is_authenticated and not token:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        return HttpResponseForbidden('Archivio: accesso non consentito.')
    oggi = timezone.localdate()
    lunedi = leggi_data(request.GET.get('settimana'), None)
    if lunedi is None:  # di solito la settimana appena finita
        lunedi = oggi - timedelta(days=oggi.weekday() + 7)
    lunedi -= timedelta(days=lunedi.weekday())
    nome, f, n_pulizie, n_file = crea_zip(lunedi)
    f.seek(0, 2)
    peso = f.tell()
    f.seek(0)
    ArchivioPulizie.objects.update_or_create(lunedi=lunedi, defaults={
        'pulizie': n_pulizie, 'file': n_file, 'byte': peso,
        'da': 'script settimanale' if con_chiave else (getattr(getattr(request.user, 'dipendente', None), 'nome_breve', '') or request.user.get_username())[:60]})
    return FileResponse(f, as_attachment=True, filename=nome, content_type='application/zip')
