"""Pagine delle pulizie per tutti i dipendenti (Giulia, 12/11/2026): Programma (Giorno · Settimana),
«In corso adesso» e la scheda della singola pulizia con i suoi passaggi e i tasti di chi deve agire."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import piano_pulizie as pp
from .models import AvvisoPulizia, Dipendente, ElementoPulizia, Mansione, Pulizia, Turno, esente_pulizie

GIORNI = ['Lunedì', 'Martedì', 'Mercoledì', 'Giovedì', 'Venerdì', 'Sabato', 'Domenica']
MESI = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto', 'settembre', 'ottobre', 'novembre',
        'dicembre']


def _data(valore, predefinita):
    from .views import leggi_data

    return leggi_data(valore, predefinita)


def _puo_straordinaria(utente):
    from .views_programma import puo_programmare

    return puo_programmare(utente, 'pulizia')


def _titolo_giorno(g):
    return f'{GIORNI[g.weekday()]} {g.day} {MESI[g.month - 1]}'


@login_required
def programma_pulizie(request):
    oggi = timezone.localdate()
    vista = 'settimana' if request.GET.get('vista') == 'settimana' else 'giorno'
    giorno = _data(request.GET.get('giorno'), oggi)
    area = request.GET.get('area', '')
    if area not in dict(pp.AREE):
        area = ''
    contesto = {'vista': vista, 'giorno': giorno, 'oggi': oggi, 'area': area, 'aree': pp.AREE,
                'puo_straordinaria': _puo_straordinaria(request.user)}
    if vista == 'giorno':
        piano = pp.piano_giorno(giorno, oggi)
        contesto.update(
            titolo=_titolo_giorno(giorno), prec=giorno - timedelta(days=1), succ=giorno + timedelta(days=1),
            blocchi=[{'sigla': s, 'nome': pp.NOMI[s][0], 'ore': pp.NOMI[s][1], 'classe': pp.CLASSI[s],
                      'voci': [v for v in piano[s] if not area or v['area'] == area]} for s in pp.ORDINE],
        )
        # chi è il Capo Turno dell'Impianto 1, sotto la barra del turno (Giulia, 01/12/2026, proposta A)
        for b in contesto['blocchi']:
            b['ct'] = pp.testo_capi(pp.capi_turno_imp1(giorno, b['sigla'])) if any(v['area'] == 'IMP1' for v in b['voci']) else None
        contesto['vuoto'] = not any(b['voci'] for b in contesto['blocchi'])
    else:
        lunedi = giorno - timedelta(days=giorno.weekday())
        giorni = [lunedi + timedelta(days=i) for i in range(7)]
        righe = {s: [] for s in pp.ORDINE}
        for g in giorni:
            piano = pp.piano_giorno(g, oggi)
            for s in pp.ORDINE:
                voci = [v for v in piano[s] if not area or v['area'] == area]
                c = pp.conteggi(voci)
                if not voci:
                    testo, classe = '–', 'vuota'
                elif g < oggi and c['ok'] == c['tot']:
                    testo, classe = '✓', 'tutte'
                elif g <= oggi:
                    testo, classe = f"{c['ok']}/{c['tot']}", 'tutte' if c['ok'] == c['tot'] else ('avanti' if c['avanti'] else 'ferme')
                else:
                    testo, classe = str(c['tot']), 'futura'
                speciale = any(v['settimanale'] or v['straordinaria'] for v in voci)
                righe[s].append({'giorno': g, 'testo': testo, 'classe': classe, 'speciale': speciale})
        fine = lunedi + timedelta(days=6)
        contesto.update(
            titolo=f'{lunedi.day}{" " + MESI[lunedi.month - 1] if lunedi.month != fine.month else ""} – {fine.day} {MESI[fine.month - 1]}',
            prec=lunedi - timedelta(days=7), succ=lunedi + timedelta(days=7),
            giorni=[{'data': g, 'sigla': GIORNI[g.weekday()][:3], 'oggi': g == oggi} for g in giorni],
            righe=[{'sigla': s, 'classe': pp.CLASSI[s], 'celle': righe[s]} for s in pp.ORDINE],
        )
    return render(request, 'turni/pulizie_programma.html', contesto)


def _fasce_in_corso(adesso):
    """I turni che stanno lavorando adesso (es. alle 10: 1° turno e giornaliero)."""
    ore = adesso.hour + adesso.minute / 60
    attivi = set()
    if 6 <= ore < 14:
        attivi.add('1T')
    if 14 <= ore < 22:
        attivi.add('2T')
    if 8 <= ore < 17.5:
        attivi.add('G')
    if ore >= 22 or ore < 6:
        attivi.add('N')
    return attivi


@login_required
def pulizie_adesso(request):
    """Timeline 4 (Giulia, 12/11): i turni del giorno in ordine 1T, 2T, G, N con la barra di avanzamento;
    quello in corso è aperto e mostra le pulizie divise per impianto."""
    adesso = timezone.localtime()
    oggi = adesso.date()
    giorno = _data(request.GET.get('giorno'), oggi)
    piano = pp.piano_giorno(giorno, oggi)
    # prima delle 6 la notte in corso è quella cominciata ieri
    notte_ieri = giorno == oggi and adesso.hour < 6
    if notte_ieri:
        piano['N'] = pp.piano_giorno(oggi - timedelta(days=1), oggi)['N']
    attivi = _fasce_in_corso(adesso) if giorno == oggi else set()
    aperto = request.GET.get('apri', '')
    turni = []
    for s in pp.ORDINE:
        voci = piano[s]
        c = pp.conteggi(voci)
        aree = []
        for a, nome in pp.AREE:
            del_area = [v for v in voci if v['area'] == a]
            if del_area:
                # sotto «Impianto 1» chi è il Capo Turno (Giulia, 01/12/2026, proposta A)
                ct = pp.testo_capi(pp.capi_turno_imp1(oggi - timedelta(days=1) if s == 'N' and notte_ieri else giorno, s)) if a == 'IMP1' else None
                aree.append({'nome': nome, 'voci': del_area, 'ct': ct})
        turni.append({
            'sigla': s, 'nome': pp.NOMI[s][0] + (' (da ieri sera)' if s == 'N' and notte_ieri else ''), 'ore': pp.NOMI[s][1],
            'classe': pp.CLASSI[s], 'adesso': s in attivi, 'aperto': (s == aperto) or (not aperto and s in attivi),
            'aree': aree, 'ok': c['ok'], 'tot': c['tot'], 'perc': 5 * round(20 * c['ok'] / c['tot']) if c['tot'] else 0,
        })
    return render(request, 'turni/pulizie_adesso.html', {
        'turni': turni, 'giorno': giorno, 'titolo': _titolo_giorno(giorno), 'ora': adesso if giorno == oggi else None,
        'prec': giorno - timedelta(days=1), 'succ': giorno + timedelta(days=1), 'oggi': oggi,
    })


# ---------------------------------------------------------------- scheda della singola pulizia

def gruppo_di(p):
    """La stessa voce, lo stesso giorno e turno (es. le macchine ottiche dei due operatori)."""
    if not p.elemento_id:
        return [p]
    return list(Pulizia.objects.filter(elemento=p.elemento, turno__data=p.turno.data, turno__fascia__in=pp.fasce_di(pp.sigla(p.turno.fascia)))
                .select_related('turno__dipendente', 'elemento', 'fatta_da', 'ok_capoturno_da__dipendente',
                                'ok_manutentore_da__dipendente', 'verificata_da__dipendente').order_by('pk'))


def _e_capo(utente, p):
    from .views import fasce_del_capo

    f = pp.FASCE[pp.sigla(p.turno.fascia)]
    return f in fasce_del_capo(utente, p.turno.data)


def _e_manutentore(utente, p):
    from .pulizie import manutentore_del_turno

    m = manutentore_del_turno(p.turno)
    dip = getattr(utente, 'dipendente', None)
    return bool(dip and ((m and m.dipendente_id == dip.pk) or Mansione.MANUTENTORE in dip.mansioni))


def _chi(u):
    if u is None:
        return ''
    return getattr(getattr(u, 'dipendente', None), 'nome_breve', '') or u.get_username()


def passaggi(righe):
    """I passaggi della pulizia, come nella timeline 1: fatto (verde), in corso (giallo) o ancora da fare (grigio)."""
    p = righe[0]
    e = p.elemento
    via = pp.percorso(p)
    ora = lambda d: timezone.localtime(d).strftime('%H:%M') if d else ''  # noqa: E731
    primo = lambda campo: min((getattr(r, campo) for r in righe if getattr(r, campo)), default=None)  # noqa: E731
    fatta = primo('fatta_il')
    passi = []
    # niente passaggio «Avviso» nella cronologia: l'orario dell'avviso resta nella riga «Quando» (Giulia, 24/11/2026)
    if e and e.con_avvio:
        iniziata = primo('iniziata_il')
        passi.append({'testo': 'Pulizia iniziata', 'ora': ora(iniziata), 'fatto': bool(iniziata)})
    if any(r.stato == Pulizia.Stato.NON_ESEGUITA for r in righe):
        passi.append({'testo': 'Non eseguita: a fine turno non risultava fatta', 'ora': '', 'fatto': False, 'no': True})
        return passi
    tutte_fatte = all(r.stato != Pulizia.Stato.DA_FARE for r in righe)
    chi_f = ', '.join(dict.fromkeys(r.fatta_da.nome_breve for r in righe if r.fatta_da_id))
    passi.append({'testo': ('Controllo fatto' if e and (e.controllo or 'controllo' in (e.tasto or '').lower()) else 'Conclusa')
                  + (f' · fatta da {chi_f}' if chi_f else ''),
                  'ora': ora(fatta), 'fatto': tutte_fatte})
    if via == 'CT_RP':
        ok = primo('ok_capoturno_il')
        chi_c = next((_chi(r.ok_capoturno_da) for r in righe if r.ok_capoturno_da_id), '')
        passi.append({'testo': 'Confermata dal Capo Turno' + (f' ({chi_c})' if chi_c else ''), 'ora': ora(ok),
                      'fatto': all(r.ok_capoturno_il or r.stato in Pulizia.CHIUSE for r in righe),
                      'attesa': tutte_fatte and not ok})
    if via == 'CT':  # controllo vagli: l'approvazione del Capo Turno lo chiude (Giulia, 04/12/2026)
        ok = max((r.verificata_il for r in righe if r.verificata_il), default=None)
        chi_c = next((_chi(r.verificata_da) for r in righe if r.verificata_da_id), '')
        rifare = any(r.stato == Pulizia.Stato.SEGNALATA for r in righe)
        passi.append({'testo': 'Da rifare (Capo Turno)' if rifare else 'Approvata dal Capo Turno' + (f' ({chi_c})' if chi_c else ''),
                      'ora': ora(ok), 'fatto': all(r.stato in Pulizia.CHIUSE for r in righe), 'no': rifare,
                      'attesa': tutte_fatte and not ok})
    if via not in ('NESSUNA', 'CT'):
        conv = [r for r in righe if r.stato in Pulizia.CHIUSE]
        rifare = any(r.stato == Pulizia.Stato.SEGNALATA for r in righe)
        esito = next((r.get_stato_display() for r in conv if r.stato != Pulizia.Stato.VERIFICATA), 'Convalidata')
        passi.append({'testo': 'Da rifare (responsabile piazzale)' if rifare else f'{esito} dal responsabile piazzale',
                      'ora': ora(max((r.verificata_il for r in conv if r.verificata_il), default=None)),
                      'fatto': len(conv) == len(righe), 'no': rifare,
                      'attesa': any(pp.va_al_rp(r) for r in righe)})
    return passi


def _avvisa_rp(utente, p):
    from . import manutenzione as mn
    from .pulizie import resp_piazzale

    mn.avvisa(resp_piazzale(), utente, f'✅ {p.titolo} · {p.turno.dipendente.nome_breve}', 'Confermata dal Capo Turno: da convalidare',
              reverse('turni:convalida_rp', args=[p.pk]), tipo='pulizia_rp', oggetto_id=p.pk)


def _serve(e):
    """Le foto previste dalla colonna «Foto» del file: (prima, dopo)."""
    M = ElementoPulizia.Modo
    if not e:
        return False, False
    return e.modo == M.PULIZIA_FOTO, e.modo in (M.PULIZIA_FOTO, M.FOTO_DOPO, M.CONTROLLO_FOTO)


@login_required
def pulizia_voce(request, pk):
    from .pulizie import avvisa_non_eseguibile, conferma_il_capo, ha_file, salva_file, usa_telefono

    p = get_object_or_404(Pulizia.objects.select_related('turno__dipendente', 'elemento'), pk=pk)
    righe = gruppo_di(p)
    e = p.elemento
    capo = _e_capo(request.user, p)
    dip = getattr(request.user, 'dipendente', None)
    mie = [r for r in righe if dip and r.turno.dipendente_id == dip.pk and usa_telefono(r.turno)
           and r.stato in (Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA)]
    da_fare = [r for r in righe if r.stato in (Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA)]
    iniziata = any(r.iniziata_il for r in righe)
    torna = reverse('turni:pulizia_voce', args=[p.pk])
    serve_prima, serve_dopo = _serve(e)

    def errore_file(ex):
        msg = str(ex)
        return f'{msg[:1].upper()}{msg[1:]}.' if 'troppo grande' in msg else 'Una foto non si legge: riprova a scattarla.'

    if request.method == 'POST':
        from . import foto_anticipo

        foto_anticipo.aggiungi_alla_richiesta(request, p)  # foto già mandate appena scelte (Giulia, 01/12/2026)
        azione = request.POST.get('azione')
        adesso = timezone.now()
        if azione == 'iniziata' and e and e.con_avvio and da_fare and capo:
            Pulizia.objects.filter(pk__in=[r.pk for r in da_fare]).update(iniziata_il=adesso)
            messages.success(request, f'{e.nome}: pulizia iniziata.')
        elif azione in ('conclusa', 'conferma') and capo and da_fare:
            if not da_fare[0].disponibile:
                messages.error(request, f'{p.titolo} si conferma dalle {timezone.localtime(da_fare[0].da_quando):%H:%M}.')
                return redirect(torna)
            prima = request.FILES.getlist('foto_prima')
            dopo = request.FILES.getlist('foto')
            if serve_prima and not prima and not all(ha_file(r, 'PRIMA') for r in da_fare):
                messages.error(request, 'Serve la foto prima della pulizia.')
                return redirect(torna)
            if serve_dopo and not dopo and not all(ha_file(r, 'DOPO') for r in da_fare):
                messages.error(request, 'Serve la foto della pulizia finita.')
                return redirect(torna)
            # chi l'ha fatta davvero (a volte un collega libero in quel momento)
            fatta_da = None
            scelto = request.POST.get('fatta_da') or ''
            if scelto.isdigit():
                fatta_da = Dipendente.objects.filter(pk=scelto, attivo=True).first()
            for r in da_fare:
                try:
                    for files in (prima, dopo):
                        for f in files:
                            f.seek(0)
                    salva_file(r, prima, 'PRIMA')
                    salva_file(r, dopo, 'DOPO')
                except Exception as ex:
                    messages.error(request, errore_file(ex))
                    return redirect(torna)
                r.stato, r.fatta_il = Pulizia.Stato.FATTA, adesso
                if fatta_da and len(da_fare) == 1:
                    r.fatta_da = fatta_da
                r.nota = (request.POST.get('nota') or '').strip()[:300] or r.nota
                r.ok_capoturno_da, r.ok_capoturno_il = request.user, adesso
                if pp.percorso(r) in ('NESSUNA', 'CT'):  # conferma del Capo Turno = verifica: va in archivio
                    r.stato, r.verificata_il = Pulizia.Stato.VERIFICATA, adesso
                    r.verificata_da = request.user
                r.save()
            if pp.percorso(da_fare[0]) not in ('NESSUNA', 'CT'):
                _avvisa_rp(request.user, da_fare[0])
            foto_anticipo.usate(request, p)
            if pp.percorso(da_fare[0]) in ('NESSUNA', 'CT'):  # ottiche e pavimentazione: basta il Capo Turno (Giulia, 01/12/2026)
                messages.success(request, f'{p.titolo}: confermata, va in archivio.')
            else:
                messages.success(request, f'{p.titolo}: confermata, inviata al responsabile piazzale.')
        elif azione == 'impedita' and capo and da_fare:
            # «Non si può fare» / «Non effettuata» del Capo Turno: nota e foto obbligatorie (il motivo si scrive nella nota, Giulia 22/11/2026)
            nota = (request.POST.get('nota') or '').strip()
            foto = request.FILES.getlist('foto')
            if not nota or not foto:
                messages.error(request, 'Servono la nota e la foto che mostra il motivo.')
                return redirect(torna + '?fai=impedita')
            for r in da_fare:
                try:
                    for f in foto:
                        f.seek(0)
                    salva_file(r, foto, 'MOTIVO')
                except Exception as ex:
                    messages.error(request, errore_file(ex))
                    return redirect(torna + '?fai=impedita')
                r.nota = nota[:300]
                r.stato, r.fatta_il = Pulizia.Stato.IMPEDITA, adesso
                r.save()
            avvisa_non_eseguibile(request.user, da_fare[0])
            messages.success(request, f'Segnalato: {p.titolo}. I Capi Turno e il responsabile piazzale sono stati avvisati.')
        else:
            messages.error(request, 'Questa azione adesso non è possibile.')
        return redirect(torna)

    # chi può aver fatto la pulizia: chi lavora in quel turno (per cambiare il nome, es. pozzetti)
    # menu «Fatta da» (Giulia, 01/12/2026, proposta A): parte da chi era assegnato, in cima e segnato «(assegnata)»;
    # sotto i colleghi in turno (X e Y no: non fanno pulizie)
    colleghi = []
    if capo and da_fare and len(da_fare) == 1:
        assegnato = da_fare[0].turno.dipendente
        colleghi = [assegnato] + [t.dipendente for t in Turno.objects.filter(
            data=p.turno.data, fascia__in=pp.fasce_di(pp.sigla(p.turno.fascia)), dipendente__attivo=True, capoturno=False)
            .exclude(dipendente=assegnato).select_related('dipendente').order_by('dipendente__nome')
            if t.lavora and not esente_pulizie(t.dipendente)]
    s = pp.sigla(p.turno.fascia)
    return render(request, 'turni/pulizia_voce.html', {
        'p': p, 'righe': righe, 'e': e, 'passi': passaggi(righe),
        'persone': [f'{r.fatta_da.nome_breve} al posto di {r.turno.dipendente.nome_breve}'
                    if r.fatta_da_id and r.fatta_da_id != r.turno.dipendente_id
                    else (r.fatta_da.nome_breve if r.fatta_da_id else r.turno.dipendente.nome_breve) for r in righe],
        'sigla': s, 'classe': pp.CLASSI.get(s, ''), 'nome_turno': pp.NOMI.get(s, ('', ''))[0],
        'area': dict(pp.AREE).get(pp.area_di(p.turno, e), ''), 'quando': pp.quando_si_fa(e, p.turno) if e else ('Straordinaria · turno intero' if p.straordinaria else p.durata_testo),
        'stato': pp.STATI[pp.stato_gruppo([pp.stato_di(r) for r in righe])],
        'capo': capo, 'mie': mie, 'da_fare': da_fare, 'iniziata': iniziata,
        'capi_ct': ', '.join(pp.capi_turno_imp1(p.turno.data, s)) if conferma_il_capo(p) else '',
        'colleghi': colleghi, 'assegnata_a': da_fare[0].turno.dipendente_id if len(da_fare) == 1 else None,
        'via_ct': pp.percorso(p) == 'CT_RP', 'serve_prima': serve_prima, 'serve_foto': serve_dopo,
        'nome_corto': pp.nome_corto(e) if e else '', 'fai': request.GET.get('fai', ''),
        'allegati': [a for r in righe for a in r.allegati.all()],
        'principali': [(reverse('turni:foto', args=[r.pk]) + q, nome) for r in righe for campo, q, nome in (
            ('foto_richiesta', '?quale=richiesta', 'Richiesta'), ('foto_prima', '?quale=prima', 'Prima'), ('foto', '', 'Dopo'))
            if getattr(r, campo)],
        'tasto': (e.tasto if e and e.tasto else 'Conferma pulizia'),
    })


@login_required
def avviso_pulizia(request, pk):
    """L'avviso con i 3 tasti (file del 21/11/2026): Effettuata (la stessa scheda di «Conferma pulizia»),
    Non effettuata (la schermata «Non si può fare»), Ricordamelo tra 15 o 30 minuti. I tasti li usa solo chi conferma."""
    from .pulizie import link_effettuata, link_non_effettuata, puo_rispondere_avviso

    p = get_object_or_404(Pulizia.objects.select_related('turno__dipendente', 'elemento'), pk=pk)
    e = p.elemento
    if e is None or not e.avviso:
        return redirect('turni:pulizia_voce', p.pk)
    puo = puo_rispondere_avviso(request.user, p)
    if request.method == 'POST':
        minuti = request.POST.get('minuti')
        if not puo or minuti not in ('15', '30'):
            messages.error(request, 'Questa azione adesso non è possibile.')
            return redirect('turni:avviso_pulizia', p.pk)
        quando = timezone.now() + timedelta(minutes=int(minuti))
        a, _ = AvvisoPulizia.objects.get_or_create(chiave=pp.chiave_avviso(p), defaults={'ultimo_il': timezone.now()})
        a.rimanda_al = quando
        a.save(update_fields=['rimanda_al'])
        scade = p.turno.fine + pp.MARGINE_FINE_TURNO
        if quando >= scade:
            messages.info(request, f"Il tempo per confermarla finisce alle {timezone.localtime(scade):%H:%M}: l'avviso non tornerà. "
                                   "Se a quell'ora non è fatta, risulterà Non eseguita.")
        else:
            messages.success(request, f'Va bene: te lo ricordo alle {timezone.localtime(quando):%H:%M}.')
        return redirect('turni:notifiche')
    titolo, testo = pp.testi(e)
    return render(request, 'turni/avviso_pulizia.html', {
        'p': p, 'e': e, 'titolo': titolo, 'testo': testo, 'puo': puo,
        'fatta': p.stato not in (Pulizia.Stato.DA_FARE, Pulizia.Stato.SEGNALATA),
        'stato': pp.STATI[pp.stato_di(p)],
        'effettuata': link_effettuata(p), 'non_effettuata': link_non_effettuata(p),
        'controllo': e.controllo,
    })


# ---------------------------------------------------------------- richieste al responsabile piazzale (Giulia, 13/11/2026)

@login_required
def richiesta_rp(request, pk):
    """Il RP vede la richiesta (cosa, dove, quando, chi la chiede, foto) e la assegna a chi lavora in quel turno, o la rifiuta."""
    from django.core.exceptions import PermissionDenied

    from .models import Luogo, Straordinaria
    from .pulizie import approva_richiesta, e_resp_piazzale, in_turno, rifiuta_richiesta

    s = get_object_or_404(Straordinaria.objects.select_related('chiesta_da__dipendente', 'proposta_a__dipendente'), pk=pk)
    from .pulizie import fa_da_rp

    rp = fa_da_rp(request.user)
    if not rp and s.chiesta_da_id != request.user.pk:
        raise PermissionDenied
    fascia = s.turno if s.turno in ('1T', '2T', 'N', 'G') else '1T'
    vicini, altri = in_turno(s.giorno, fascia, s.luogo)
    capo = next((t for t in vicini + altri if t.capoturno), None)
    if request.method == 'POST' and rp and s.stato == Straordinaria.Stato.ATTESA:
        if request.POST.get('azione') == 'approva':
            t = next((x for x in vicini + altri if str(x.pk) == request.POST.get('turno')), None)
            if not t:
                messages.error(request, 'Scegli a chi assegnarla.')
                return redirect('turni:richiesta_rp', s.pk)
            approva_richiesta(request.user, s, t)
            messages.success(request, f'Pulizia approvata e assegnata a {t.dipendente.nome_breve}.')
        elif request.POST.get('azione') == 'rifiuta':
            rifiuta_richiesta(request.user, s, (request.POST.get('nota') or '').strip())
            messages.success(request, 'Richiesta non approvata: avvisato chi l\'aveva chiesta.')
        from .models import Notifica

        Notifica.objects.filter(utente=request.user, tipo='straordinaria', oggetto_id=s.pk).update(
            esito='confermata' if s.stato == Straordinaria.Stato.INOLTRATA else 'rifiutata')
        return redirect('turni:pulizie_piazzale')
    return render(request, 'turni/richiesta_rp.html', {
        's': s, 'rp': rp, 'nome_luogo': Luogo(s.luogo).label if s.luogo in Luogo.values else s.luogo,
        'chi': getattr(getattr(s.chiesta_da, 'dipendente', None), 'nome_breve', '') or (s.chiesta_da.get_username() if s.chiesta_da else ''),
        'persone': vicini + altri, 'proposto': s.proposta_a_id or (capo.pk if capo else None), 'classe': pp.CLASSI.get(fascia, ''),
        'nome_turno': pp.NOMI.get(fascia, ('', ''))[0],
    })


@login_required
def foto_richiesta_rp(request, pk):
    from django.core.exceptions import PermissionDenied
    from django.http import FileResponse, Http404

    from .models import Straordinaria
    from .pulizie import e_resp_piazzale

    s = get_object_or_404(Straordinaria, pk=pk)
    from .pulizie import fa_da_rp

    if not (fa_da_rp(request.user) or s.chiesta_da_id == request.user.pk):
        raise PermissionDenied
    if not s.foto:
        raise Http404
    return FileResponse(s.foto.open('rb'), content_type='image/jpeg')


# ---------------------------------------------------------------- Richieste di pulizia (proposta A, Giulia 25/11/2026)
# Un'area sola, visibile a tutti, dove finiscono tutte le richieste: quelle mandate al RP e quelle assegnate
# direttamente (dal RP o a un collega in turno). Prima finivano nel Calendario generale.

STATI_RICHIESTA = {
    'attesa': ('Da approvare', 'attesa'), 'no': ('Non approvata', 'no'), 'assegnata': ('Assegnata', 'corso'),
    'rifare': ('Da rifare', 'no'), 'fatta': ('Fatta', 'ok'), 'convalidata': ('Convalidata', 'ok'),
    'nonfatta': ('Non eseguita', 'no'), 'impedita': ('Non eseguibile', 'no'),
    'parziale': ('Convalidata in parte', 'attesa'), 'nonidonea': ('Non idonea', 'no'),
}
CHIUSE = {'no', 'convalidata', 'nonfatta', 'impedita', 'parziale', 'nonidonea'}


def _stato_pulizia(p):
    S = Pulizia.Stato
    return {S.DA_FARE: 'assegnata', S.SEGNALATA: 'rifare', S.FATTA: 'fatta', S.VERIFICATA: 'convalidata', S.PARZIALE: 'parziale', S.NON_IDONEA: 'nonidonea',
            S.NON_ESEGUITA: 'nonfatta', S.IMPEDITA: 'impedita'}.get(p.stato, 'assegnata')


GIORNI_BREVI = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']


def _giorno(d):
    return f'{GIORNI_BREVI[d.weekday()]} {d:%d/%m}'


def _nome(utente):
    if utente is None:
        return ''
    dip = getattr(utente, 'dipendente', None)
    return dip.nome_breve if dip else (utente.get_full_name() or utente.get_username())


@login_required
def richieste_pulizia(request):
    from datetime import datetime, time

    from .models import Fascia, Luogo, Straordinaria

    oggi = timezone.localdate()
    da = oggi - timedelta(days=30)
    filtro = request.GET.get('vista', 'tutte')
    io = request.user
    voci = []
    collegate = set()
    for s in (Straordinaria.objects.filter(chiesta_il__date__gte=da)
              .select_related('chiesta_da__dipendente', 'gestita_da__dipendente', 'pulizia__turno__dipendente')):
        luogo = Luogo(s.luogo).label if s.luogo in Luogo.values else s.luogo
        p = s.pulizia
        if p:
            collegate.add(p.pk)
        if s.stato == Straordinaria.Stato.ATTESA:
            stato, chi = 'attesa', f'Chiesta da {_nome(s.chiesta_da)} alle {timezone.localtime(s.chiesta_il):%H:%M} · al Responsabile Piazzale'
        elif s.stato == Straordinaria.Stato.RIFIUTATA:
            stato, chi = 'no', f'{_nome(s.chiesta_da)} → non approvata da {_nome(s.gestita_da)}'
        else:
            stato = _stato_pulizia(p) if p else 'assegnata'
            chi = f'{_nome(s.chiesta_da)} → assegnata a {p.turno.dipendente.nome_breve}' if p else f'{_nome(s.chiesta_da)} → assegnata'
        voci.append({
            'quando': s.chiesta_il, 'area': f'{luogo} · {_giorno(s.giorno)} {s.turno}', 'cosa': s.testo,
            'chi': chi, 'stato': stato, 'mia': s.chiesta_da_id == io.pk,
            'url': reverse('turni:pulizia_voce', args=[p.pk]) if p else (
                reverse('turni:richiesta_rp', args=[s.pk]) if s.chiesta_da_id == io.pk or pp_e_rp(io) else ''),
            'tipo': 'Straordinaria' if s.tipo == Straordinaria.Tipo.STRAORDINARIA else '',
        })
    for p in (Pulizia.objects.filter(richiesta_da__isnull=False, turno__data__gte=da)
              .exclude(pk__in=collegate).select_related('turno__dipendente', 'richiesta_da__dipendente', 'elemento')):
        t = p.turno
        voci.append({
            'quando': timezone.make_aware(datetime.combine(t.data, time(0))),
            'area': f'{p.titolo} · {_giorno(t.data)} {Fascia(t.fascia).label if t.fascia in Fascia.values else t.fascia}',
            'cosa': p.nota if p.elemento_id is None and len(p.nota or '') > 40 else '',
            'chi': f'{_nome(p.richiesta_da)} → assegnata a {t.dipendente.nome_breve}',
            'stato': _stato_pulizia(p), 'mia': p.richiesta_da_id == io.pk,
            'url': reverse('turni:pulizia_voce', args=[p.pk]), 'tipo': '',
        })
    for v in voci:
        v['etichetta'], v['classe'] = STATI_RICHIESTA[v['stato']]
    conta = {'attesa': sum(v['stato'] == 'attesa' for v in voci)}
    if filtro == 'mie':
        voci = [v for v in voci if v['mia']]
    elif filtro == 'attesa':
        voci = [v for v in voci if v['stato'] == 'attesa']
    elif filtro == 'chiuse':
        voci = [v for v in voci if v['stato'] in CHIUSE]
    else:
        filtro = 'tutte'
    voci.sort(key=lambda v: v['quando'], reverse=True)
    return render(request, 'turni/richieste_pulizia.html', {'voci': voci, 'filtro': filtro, 'conta': conta})


def pp_e_rp(utente):
    from .pulizie import fa_da_rp

    return fa_da_rp(utente)


@login_required
def notturne(request):
    """«Notturne di stanotte» (Giulia, 01/12/2026): il RP scrive la lista (area tra le 12, titolo, descrizione, foto)
    e la manda al Capo Turno del Notturno; se il RP non c'è, la scrive il Capo Turno del Notturno per sé."""
    from django.core.exceptions import PermissionDenied

    from .models import Luogo, VoceNotturna
    from .pulizie import (LUOGHI_PULIZIA, ORA_NOTTE, capi_della_notte, e_resp_piazzale, manda_notturne, salva_foto,
                          scrive_notturne)
    from .views_manutenzione import ICONE_LUOGHI

    if not scrive_notturne(request.user):
        raise PermissionDenied
    oggi = timezone.localdate()
    capi = capi_della_notte(oggi)
    rp = e_resp_piazzale(request.user)
    io = getattr(getattr(request.user, 'dipendente', None), 'pk', None)
    if not rp:
        capi = [c for c in capi if c.dipendente_id == io]  # il Capo Turno la scrive per sé
    aree = [(v, Luogo(v).label, ICONE_LUOGHI.get(v, '📍')) for v in LUOGHI_PULIZIA]
    if request.method == 'POST':
        azione = request.POST.get('azione')
        if azione == 'aggiungi':
            luogo = request.POST.get('area') if request.POST.get('area') in LUOGHI_PULIZIA else ''
            titolo = (request.POST.get('titolo') or '').strip()[:100]
            if not luogo or not titolo:
                messages.error(request, "Scegli l'area e scrivi il titolo.")
                return render(request, 'turni/notturne.html', {'aggiungi': True, 'aree': aree, 'area': luogo,
                                                                'titolo': titolo, 'descrizione': request.POST.get('descrizione', '')})
            v = VoceNotturna(giorno=oggi, luogo=luogo, titolo=titolo, creata_da=request.user,
                             descrizione=(request.POST.get('descrizione') or '').strip()[:300])
            if request.FILES.get('foto'):
                try:
                    salva_foto(v, request.FILES['foto'])
                except Exception:
                    messages.error(request, 'La foto non si legge: riprova a scattarla.')
                    return redirect(reverse('turni:notturne') + '?aggiungi=1')
            v.save()
            messages.success(request, f'Aggiunta alla lista: {titolo}.')
        elif azione == 'togli':
            VoceNotturna.objects.filter(pk=request.POST.get('voce'), giorno=oggi, pulizia__isnull=True).delete()
        elif azione == 'manda':
            capo = next((c for c in capi if str(c.pk) == request.POST.get('turno')), None) or (capi[0] if len(capi) == 1 else None)
            if not capo:
                messages.error(request, 'Scegli il Capo Turno del Notturno.')
            else:
                voci = manda_notturne(request.user, capo, oggi)
                if voci:
                    messages.success(request, f'Lista mandata a {capo.dipendente.nome_breve}: {len(voci)} pulizi'
                                              f'{"a" if len(voci) == 1 else "e"}.' if capo.dipendente_id != io else
                                     'Lista pronta: passa ogni pulizia a chi è in squadra dalla pagina Pulizia.')
                else:
                    messages.error(request, 'La lista è vuota: aggiungi almeno una pulizia.')
        return redirect('turni:notturne')
    if request.GET.get('aggiungi'):
        return render(request, 'turni/notturne.html', {'aggiungi': True, 'aree': aree})
    voci = list(VoceNotturna.objects.filter(giorno=oggi).select_related('pulizia__turno__dipendente'))
    for v in voci:
        v.nome_area, v.icona = Luogo(v.luogo).label if v.luogo in Luogo.values else v.luogo, ICONE_LUOGHI.get(v.luogo, '📍')
    adesso = timezone.localtime()
    da_mandare = [v for v in voci if not v.pulizia_id]
    scadenza = adesso.replace(hour=ORA_NOTTE, minute=0, second=0, microsecond=0)
    return render(request, 'turni/notturne.html', {
        'capi': capi, 'rp': rp, 'da_mandare': da_mandare, 'mandate': [v for v in voci if v.pulizia_id],
        'ora_notte': ORA_NOTTE, 'mancano': _mancano(int((scadenza - adesso).total_seconds() // 60)),
        'in_ritardo': adesso >= scadenza and not any(v.pulizia_id for v in voci)})


def _mancano(minuti):
    if minuti <= 0:
        return ''
    if minuti < 60:
        return f'{minuti} min'
    ore = minuti // 60
    return f'{ore} or{"a" if ore == 1 else "e"}' + (f' e {minuti % 60} min' if minuti % 60 else '')


@login_required
def foto_notturna(request, pk):
    from django.core.exceptions import PermissionDenied
    from django.http import FileResponse, Http404

    from .models import VoceNotturna
    from .pulizie import scrive_notturne

    v = get_object_or_404(VoceNotturna, pk=pk)
    if not (scrive_notturne(request.user, v.giorno) or request.user.is_staff):
        raise PermissionDenied
    if not v.foto:
        raise Http404
    return FileResponse(v.foto.open('rb'), content_type='image/jpeg')
