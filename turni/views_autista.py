"""Pagina dell'autista nell'app del telefono (Trasporti step 5, richiesta #62): vedi turni/autista.py."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import autista as au
from .models import DocumentoServizio, LuogoTrasporti, MezzoTrasporto, Servizio

TONI = {'PROGRAMMATO': 'blu', 'IN_ORARIO': 'verde', 'PROBLEMA': 'arancio', 'IN_RITARDO': 'rosso', 'CONCLUSO': 'grigio', 'ANNULLATO': 'grigio'}


def _mappa(s, prossima):
    """La tratta del servizio sulla mappa della Dashboard (Sicilia se carico e scarico sono in Sicilia)."""
    from . import mappa_trasporti as mt

    da, a = mt.posizione(s.carico), mt.posizione(s.scarico)
    if not (da and a):
        return None
    vista = 'sicilia' if min(da[1], a[1]) > 722 and max(da[0], a[0]) < 600 else 'italia'
    pos = 0.0 if prossima and prossima['tipo'] == 'carico' else (1.0 if s.stato == Servizio.Stato.CONCLUSO else 0.5)
    return mt.svg([{'da': da, 'a': a, 'stato': s.stato, 'pos': pos, 'url': '#mappa', 'scelto': True, 'titolo': s.tratta,
                    'da_nome': str(s.carico), 'a_nome': str(s.scarico)}], vista)


@login_required
def oggi(request):
    dip = getattr(request.user, 'dipendente', None)
    if not au.e_autista(dip):  # solo chi il file turni mette alla guida
        return redirect('turni:home')
    giorno = timezone.localdate()
    scelto = None
    if request.GET.get('s', '').isdigit():
        scelto = Servizio.objects.filter(pk=int(request.GET['s']), autista=dip).first()
        if scelto:
            giorno = scelto.data
    servizi = au.servizi_del_giorno(dip, giorno)
    if scelto and scelto.pk not in {s.pk for s in servizi}:
        servizi = sorted(servizi + [scelto], key=lambda s: (s.ora_carico is None, s.ora_carico or timezone.now().time()))
    tappe, prossima = au.tappe(servizi)
    s = scelto or (prossima['s'] if prossima else (servizi[-1] if servizi else None))
    tappa = prossima if prossima and prossima['s'].pk == getattr(s, 'pk', None) else next(
        (t for t in tappe if t['s'].pk == getattr(s, 'pk', None) and not t['fatta']), None)
    return render(request, 'turni/autista.html', {
        'giorno': giorno, 'oggi': giorno == timezone.localdate(), 'tappe': tappe, 's': s, 'tappa': tappa,
        'tono': TONI.get(getattr(s, 'stato', ''), 'blu'), 'mappa': _mappa(s, tappa) if s else None,
        'n_fatte': sum(1 for t in tappe if t['fatta']),
        'motivi': au.MOTIVI_PROBLEMA, 'camion': au.camion(), 'trainati': au.trainati(), 'luoghi': au.luoghi(),
        **contesto_semirimorchi(dip),
    })


@login_required
@require_POST
def azione(request, pk, cosa):
    s = get_object_or_404(Servizio, pk=pk)
    dip = getattr(request.user, 'dipendente', None)
    if dip is None or s.autista_id != dip.pk or not au.e_autista(dip):
        messages.error(request, 'Questo servizio non è tuo.')
        return redirect('turni:autista')
    pos = au.posizione(request.POST)
    torna = au.url_servizio(s)
    if s.stato in (Servizio.Stato.CONCLUSO, Servizio.Stato.ANNULLATO) and cosa != 'problema':
        messages.info(request, f'{s.numero} è già {s.get_stato_display().lower()}.')
        return redirect(torna)
    if cosa == 'carico':
        au.carico(s, request.user, pos)
        messages.success(request, f'Carico segnato alle {timezone.localtime():%H:%M}.')
    elif cosa == 'scarico':
        au.scarico(s, request.user, pos)
        messages.success(request, f'Scarico segnato alle {timezone.localtime():%H:%M}: {s.numero} concluso.')
    elif cosa == 'problema':
        motivo = request.POST.get('motivo', '')
        if motivo not in au.MOTIVI_PROBLEMA:
            messages.error(request, 'Scegli cosa succede.')
            return redirect(torna)
        foto = []
        for tipo, campo in ((DocumentoServizio.Tipo.DDT, 'foto_ddt'), (DocumentoServizio.Tipo.FIR, 'foto_fir')):
            f = request.FILES.get(campo)
            if f is not None:
                if not au.foto_valida(f):
                    messages.error(request, 'La foto è troppo grande (massimo 15 MB).')
                    return redirect(torna)
                foto.append((tipo, f))
        au.problema(s, request.user, motivo, request.POST.get('nota', '')[:200], foto, pos)
        messages.success(request, 'Problema segnalato: l\'ufficio è stato avvisato.')
    elif cosa == 'mezzo':
        tipo = request.POST.get('tipo')
        m = MezzoTrasporto.objects.filter(pk=request.POST.get('mezzo') or 0, attivo=True).first()
        if m is None:
            messages.error(request, 'Scegli il mezzo.')
            return redirect(torna)
        if tipo in ('camion', 'aggancio'):  # si prende un mezzo: in ordine o danni (step 6, richiesta #78)
            condizione, danno, errore = au.leggi_condizioni(request.POST, request.FILES)
            if errore:
                messages.error(request, errore)
                return redirect(torna)
            if tipo == 'camion':
                au.cambio_camion(s, request.user, m, pos)
                fatto = f'Cambio camion segnato: ora guidi {m.targa}.'
            else:
                au.aggancio(s, request.user, m, pos)
                fatto = f'Aggancio di {m.targa} segnato.'
            e = au.registra_condizioni(m, condizione, danno, dip, request.user, pos)
            messages.success(request, f'{fatto} {au.testo_condizioni(e)}')
        elif tipo == 'sgancio':
            luogo = LuogoTrasporti.objects.filter(pk=request.POST.get('luogo') or 0).first()
            au.sgancio(s, request.user, m, luogo, pos)
            messages.success(request, f'Sgancio di {m.targa} segnato.')
        else:
            messages.error(request, 'Scegli cosa vuoi segnare.')
    return redirect(torna)


# ---------------------------------------------------------------- semirimorchi Sarco (Logistica step 5, richiesta #77)
# Quattro tasti: «Ho caricato a…», «Lascio il semirimorchio», «Prendo il semirimorchio», «Scaricato».
# Dalla sequenza dei movimenti l'ufficio sa dove è ogni semirimorchio, cosa porta e quanto resta di sosta gratuita.

AZIONI_SR = {'caricato': 'CARICATO', 'lascio': 'LASCIATO', 'prendo': 'PRESO', 'scaricato': 'SCARICATO'}


def contesto_semirimorchi(dip):
    """Per i fogli dei quattro tasti: i semirimorchi con il loro stato, i luoghi (con la sosta gratuita), i prodotti, adesso."""
    from . import logistica as lg
    from .models import Prodotto

    stati = [lg.stato_semirimorchio(m) for m in lg.semirimorchi()]
    mio = next((st['mezzo'].pk for st in stati if st['agganciato'] and dip is not None
                and st['mezzo'].movimenti.order_by('-quando', '-pk').values_list('autista_id', flat=True).first() == dip.pk), None)
    return {'sr_stati': stati, 'sr_mio': mio, 'sr_luoghi': au.luoghi(),
            'sr_prodotti': Prodotto.objects.filter(attivo=True).order_by('nome'),
            'sr_adesso': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
            'sr_fogli': [('caricato', 'Ho caricato a…'), ('lascio', 'Lascio il semirimorchio'),
                         ('prendo', 'Prendo il semirimorchio'), ('scaricato', 'Scaricato')]}


@login_required
@require_POST
def semirimorchio(request, cosa):
    from datetime import datetime, timedelta
    from decimal import Decimal, InvalidOperation

    from . import logistica as lg
    from .models import Prodotto

    dip = getattr(request.user, 'dipendente', None)
    if not au.e_autista(dip) or cosa not in AZIONI_SR:
        return redirect('turni:home')
    torna = redirect(reverse('turni:autista') + '#semirimorchi')
    m = lg.semirimorchi().filter(pk=request.POST.get('semirimorchio') or 0).first()
    if m is None:
        messages.error(request, 'Scegli il semirimorchio.')
        return torna
    luogo = LuogoTrasporti.objects.filter(pk=request.POST.get('luogo') or 0, attivo=True).first()
    luogo_testo = (request.POST.get('luogo_testo') or '').strip()[:120]
    if cosa != 'prendo' and luogo is None and not luogo_testo:
        messages.error(request, 'Scegli il luogo (o scrivilo se non è nell\'elenco).')
        return torna
    quando = None
    if cosa == 'lascio' and request.POST.get('quando'):
        try:
            quando = timezone.make_aware(datetime.strptime(request.POST['quando'], '%Y-%m-%dT%H:%M'))
        except ValueError:
            messages.error(request, 'La data e l\'ora non sono valide.')
            return torna
        # l'ora proposta è adesso; si può correggere, ma non prima dell'ultimo movimento né nel futuro
        ultimo = m.movimenti.order_by('-quando').values_list('quando', flat=True).first()
        if quando > timezone.now() + timedelta(hours=1) or (ultimo and quando < ultimo):
            messages.error(request, f'L\'ora deve essere dopo l\'ultimo movimento di {m.targa}'
                                    + (f' ({timezone.localtime(ultimo):%d/%m %H:%M})' if ultimo else '') + ' e non nel futuro.')
            return torna
    condizione = danno = None
    if cosa == 'prendo':  # in ordine o danni, prima di agganciarlo (step 6, richiesta #78)
        condizione, danno, errore = au.leggi_condizioni(request.POST, request.FILES)
        if errore:
            messages.error(request, errore)
            return torna
    dati = {}
    if cosa == 'caricato':
        foto = request.FILES.get('foto_ddt')
        numero = (request.POST.get('numero_ddt') or '').strip()[:40]
        try:
            t = Decimal((request.POST.get('quantita_t') or '').replace(',', '.'))
        except InvalidOperation:
            t = None
        prodotto = Prodotto.objects.filter(pk=request.POST.get('prodotto') or 0, attivo=True).first()
        destinazione = LuogoTrasporti.objects.filter(pk=request.POST.get('destinazione') or 0, attivo=True).first()
        if prodotto is None or t is None or not (0 < t < 100) or destinazione is None or not numero:
            messages.error(request, 'Scrivi cosa hai caricato, le tonnellate, per chi e il numero del DDT.')
            return torna
        if foto is None:
            messages.error(request, 'Fai la foto del DDT: serve all\'amministrazione.')
            return torna
        if not au.foto_valida(foto):
            messages.error(request, 'La foto è troppo grande (massimo 15 MB).')
            return torna
        dati = {'prodotto': prodotto, 'quantita_t': t, 'destinazione': destinazione, 'numero_ddt': numero, 'foto_ddt': foto}
    mv = lg.registra_movimento(m, AZIONI_SR[cosa], quando=quando, luogo=luogo if cosa != 'prendo' else None,
                               luogo_testo=luogo_testo if cosa != 'prendo' else '', autista=dip, dall_app=True,
                               note=(request.POST.get('note') or '').strip()[:200], chi=request.user, **dati)
    if condizione:  # dove l'ha preso: il luogo dell'ultimo movimento prima di «Prendo»
        dove = m.movimenti.exclude(pk=mv.pk).order_by('-quando', '-pk').first()
        e = au.registra_condizioni(m, condizione, danno, dip, request.user, au.posizione(request.POST),
                                   luogo=dove.luogo if dove else None, luogo_testo=dove.luogo_testo if dove else '')
    st = lg.stato_semirimorchio(m)
    testo = {'caricato': f'Carico di {m.targa} segnato: {st["cosa"]}.',
             'lascio': f'{m.targa} lasciato a {mv.dove}.' + (f' Sosta {st["sosta"]}.' if st['sosta'] else ''),
             'prendo': f'Hai preso {m.targa}' + (f': {st["cosa"]} per {st["per_chi"]}.' if st['pieno'] else ', vuoto.'),
             'scaricato': f'{m.targa} scaricato a {mv.dove}: ora è vuoto e disponibile.'}[cosa]
    messages.success(request, testo + (f' {au.testo_condizioni(e)}' if condizione else ''))
    return torna


@login_required
@require_POST
def incidente(request):
    """«Incidente in strada», sempre visibile: foto, cosa è danneggiato, utilizzabile o no, posizione GPS se c'è."""
    dip = getattr(request.user, 'dipendente', None)
    if not au.e_autista(dip):
        return redirect('turni:home')
    torna = redirect(reverse('turni:autista') + '#incidente')
    m = MezzoTrasporto.objects.filter(pk=request.POST.get('mezzo') or 0, attivo=True).first()
    if m is None:
        messages.error(request, 'Scegli il mezzo.')
        return torna
    danno, errore = au.leggi_danno(request.POST, request.FILES)
    if errore:
        messages.error(request, errore)
        return torna
    e = au.registra_condizioni(m, 'INCIDENTE', danno, dip, request.user, au.posizione(request.POST),
                               luogo_testo=(request.POST.get('luogo_testo') or '').strip()[:120])
    messages.success(request, f'Incidente di {m.targa} segnalato' + (' con la posizione' if e.latitudine is not None else '')
                     + ('. La manutenzione è avvisata.' if e.intervento_id else ". L'ufficio lo vede nella scheda Mezzi."))
    return torna
