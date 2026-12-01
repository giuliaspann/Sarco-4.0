"""Invio anticipato delle foto delle pulizie (Giulia, 01/12/2026).

Appena l'operaio (o il Capo Turno) sceglie le foto, il telefono le rimpicciolisce e le manda una alla volta qui;
alla conferma il modulo porta solo i numeri delle foto già arrivate (campi «anticipo_foto_prima» e «anticipo_foto»),
e il server le rimette nei file della richiesta come se fossero arrivate insieme. Così il tocco finale è immediato."""

from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import FotoAnticipata, Pulizia
from .pulizie import MAX_FOTO, MAX_VIDEO

CAMPI = ('foto_prima', 'foto')


def puo_mandare(utente, p):
    from .views_pulizie_piano import _e_capo

    dip = getattr(utente, 'dipendente', None)
    return bool(utente.is_staff or (dip and p.turno.dipendente_id == dip.pk) or _e_capo(utente, p))


@login_required
@require_POST
def manda(request, pk):
    p = get_object_or_404(Pulizia.objects.select_related('turno'), pk=pk)
    if not puo_mandare(request.user, p):
        return JsonResponse({'errore': 'Non puoi mandare foto per questa pulizia.'}, status=403)
    campo = request.POST.get('campo')
    f = request.FILES.get('file')
    if campo not in CAMPI or not f:
        return JsonResponse({'errore': 'Foto mancante.'}, status=400)
    tipo = (f.content_type or '').lower()
    video = tipo.startswith('video/')
    if not (video or tipo.startswith('image/')):
        return JsonResponse({'errore': 'Si possono mandare solo foto e video.'}, status=400)
    if f.size > (MAX_VIDEO if video else MAX_FOTO):
        return JsonResponse({'errore': 'File troppo grande.'}, status=400)
    # quelle mai usate dopo 2 giorni si cancellano
    for vecchia in FotoAnticipata.objects.filter(creata_il__lt=timezone.now() - timedelta(days=2)):
        vecchia.file.delete(save=False)
        vecchia.delete()
    a = FotoAnticipata.objects.create(pulizia=p, utente=request.user, campo=campo, file=f, tipo_file=tipo[:60])
    return JsonResponse({'id': a.pk})


def aggiungi_alla_richiesta(request, p):
    """Rimette nei file della richiesta le foto già arrivate per questa pulizia (solo quelle di chi conferma)."""
    request.FILES  # carica il modulo
    for campo in CAMPI:
        ids = [i for i in request.POST.getlist(f'anticipo_{campo}') if i.isdigit()]
        if not ids:
            continue
        for a in FotoAnticipata.objects.filter(pk__in=ids, pulizia=p, utente=request.user, campo=campo).order_by('pk'):
            try:
                with a.file.open('rb') as fh:
                    dati = fh.read()
            except OSError:
                continue
            nome = a.file.name.rsplit('/', 1)[-1]
            request._files.appendlist(campo, SimpleUploadedFile(nome, dati, content_type=a.tipo_file or 'image/jpeg'))


def usate(request, p):
    """Dopo il salvataggio le copie anticipate non servono più."""
    ids = [i for c in CAMPI for i in request.POST.getlist(f'anticipo_{c}') if i.isdigit()]
    for a in FotoAnticipata.objects.filter(pk__in=ids, pulizia=p, utente=request.user):
        a.file.delete(save=False)
        a.delete()
