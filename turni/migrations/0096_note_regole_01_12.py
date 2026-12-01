"""Note di Giulia nel file «Regole Pulizie - unico.xlsx» (01/12/2026):
- Macchine ottiche (metà e fine turno) e Pavimentazione + altro: niente convalida del RP, basta la conferma del Capo Turno;
- Linea Incolore: solo foto dopo.
Le pulizie di quelle voci già confermate dal Capo Turno e in attesa del RP vanno in archivio."""

from django.db import migrations

SENZA_RP = ['Macchine ottiche - metà turno', 'Macchine ottiche - fine turno', 'Pavimentazione + altro']


def avanti(apps, schema_editor):
    Elemento = apps.get_model('turni', 'ElementoPulizia')
    Pulizia = apps.get_model('turni', 'Pulizia')
    Elemento.objects.filter(nome__in=SENZA_RP).update(convalida='NESSUNA')
    Elemento.objects.filter(nome='Linea Incolore').update(modo='FOTO_DOPO')
    for p in Pulizia.objects.filter(elemento__nome__in=SENZA_RP, stato='FATTA'):
        p.stato = 'VERIFICATA'
        p.verificata_il = p.ok_capoturno_il or p.fatta_il
        p.save(update_fields=['stato', 'verificata_il'])


def indietro(apps, schema_editor):
    Elemento = apps.get_model('turni', 'ElementoPulizia')
    Elemento.objects.filter(nome__in=SENZA_RP).update(convalida='CT_RP')
    Elemento.objects.filter(nome='Linea Incolore').update(modo='PULIZIA_FOTO')


class Migration(migrations.Migration):
    dependencies = [('turni', '0095_fascia_malattia')]
    operations = [migrations.RunPython(avanti, indietro)]
