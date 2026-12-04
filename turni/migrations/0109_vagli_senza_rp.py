"""Nota di Giulia nel file «Regole Pulizie - unico.xlsx» (03/12/2026), riga Controllo vagli zig-zag:
niente convalida del responsabile piazzale, basta la verifica del Capo Turno (Man > CT).
I controlli già approvati dal Capo Turno e in attesa del RP vanno in archivio."""

from django.db import migrations

VAGLI = 'Controllo vagli zig-zag'


def avanti(apps, schema_editor):
    Elemento = apps.get_model('turni', 'ElementoPulizia')
    Pulizia = apps.get_model('turni', 'Pulizia')
    Elemento.objects.filter(nome=VAGLI).update(
        convalida='CT',
        istruzioni='Fine turno · 60 minuti. Il Manutentore di turno (se manca, chi indica il Capo Turno): «Controllo fatto» '
                   'oppure «Segnala un problema». Conferma il Manutentore, verifica il Capo Turno e va in archivio.')
    for p in Pulizia.objects.filter(elemento__nome=VAGLI, stato='FATTA', ok_capoturno_il__isnull=False):
        p.stato, p.verificata_il, p.verificata_da_id = 'VERIFICATA', p.ok_capoturno_il, p.ok_capoturno_da_id
        p.save(update_fields=['stato', 'verificata_il', 'verificata_da'])


def indietro(apps, schema_editor):
    apps.get_model('turni', 'ElementoPulizia').objects.filter(nome=VAGLI).update(convalida='CT_RP')


class Migration(migrations.Migration):
    dependencies = [('turni', '0108_inadempienze_categorie')]
    operations = [migrations.RunPython(avanti, indietro)]
