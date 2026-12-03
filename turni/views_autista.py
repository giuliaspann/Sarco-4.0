"""Pagina dell'autista nell'app del telefono (Trasporti step 5, richiesta #62): vedi turni/autista.py."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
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
        if tipo == 'camion':
            au.cambio_camion(s, request.user, m, pos)
            messages.success(request, f'Cambio camion segnato: ora guidi {m.targa}.')
        elif tipo == 'aggancio':
            au.aggancio(s, request.user, m, pos)
            messages.success(request, f'Aggancio di {m.targa} segnato.')
        elif tipo == 'sgancio':
            luogo = LuogoTrasporti.objects.filter(pk=request.POST.get('luogo') or 0).first()
            au.sgancio(s, request.user, m, luogo, pos)
            messages.success(request, f'Sgancio di {m.targa} segnato.')
        else:
            messages.error(request, 'Scegli cosa vuoi segnare.')
    return redirect(torna)
