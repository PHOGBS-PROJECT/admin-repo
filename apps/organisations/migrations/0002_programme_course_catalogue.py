
import apps.accounts.models
import apps.organisations.models
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def copy_programmes_and_publish(apps, schema_editor):
    """Courses could belong to one programme; now to several. Items created
    before the wizards existed were already in use, so they start Active."""
    Course = apps.get_model("organisations", "Course")
    Programme = apps.get_model("organisations", "Programme")
    for course in Course.objects.exclude(programme=None):
        course.programmes.add(course.programme_id)
    Course.objects.update(status="active", wizard_step=7)
    Programme.objects.update(status="active", wizard_step=5)


class Migration(migrations.Migration):

    dependencies = [
        ('organisations', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='course',
            name='unique_course_per_programme',
        ),
        # Free the "courses" accessor for the new many-to-many field; the old
        # foreign key is copied across below and then dropped.
        migrations.AlterField(
            model_name='course',
            name='programme',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='organisations.programme'),
        ),
        migrations.AddField(
            model_name='course',
            name='announcement',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='course',
            name='category',
            field=models.CharField(blank=True, choices=[('energy_economics', 'Energy Economics'), ('energy_management', 'Energy Management'), ('petroleum_economics', 'Petroleum Economics'), ('oil_gas_management', 'Oil & Gas Management'), ('finance_investment', 'Finance & Investment'), ('leadership', 'Leadership and Management'), ('hse', 'Health, Safety & Environment'), ('other', 'Other')], max_length=30),
        ),
        migrations.AddField(
            model_name='course',
            name='code',
            field=models.CharField(blank=True, max_length=30),
        ),
        migrations.AddField(
            model_name='course',
            name='created_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='course',
            name='delivery_format',
            field=models.CharField(blank=True, choices=[('self_paced', 'Self-paced'), ('live', 'Live'), ('mixed', 'Self-paced + Live')], max_length=12),
        ),
        migrations.AddField(
            model_name='course',
            name='description',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='course',
            name='duration_unit',
            field=models.CharField(choices=[('minutes', 'Minutes'), ('hours', 'Hours'), ('days', 'Day(s)'), ('weeks', 'Week(s)'), ('months', 'Month(s)'), ('years', 'Year(s)')], default='hours', max_length=10),
        ),
        migrations.AddField(
            model_name='course',
            name='duration_value',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='instructor',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='course',
            name='level',
            field=models.CharField(blank=True, choices=[('beginner', 'Beginner'), ('intermediate', 'Intermediate'), ('advanced', 'Advanced'), ('professional', 'Professional'), ('executive', 'Executive')], max_length=20),
        ),
        migrations.AddField(
            model_name='course',
            name='live_days',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='course',
            name='live_session_end',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='live_session_start',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='live_start_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='live_weeks',
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='meeting_link',
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='course',
            name='meeting_platform',
            field=models.CharField(blank=True, choices=[('zoom', 'Zoom'), ('google_meet', 'Google Meet'), ('teams', 'Microsoft Teams')], max_length=20),
        ),
        migrations.AddField(
            model_name='course',
            name='objectives',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='course',
            name='outcomes',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='course',
            name='prerequisites',
            field=models.ManyToManyField(blank=True, related_name='required_by', to='organisations.course'),
        ),
        migrations.AddField(
            model_name='course',
            name='price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='programmes',
            field=models.ManyToManyField(blank=True, related_name='courses', to='organisations.programme'),
        ),
        migrations.AddField(
            model_name='course',
            name='requirements',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='course',
            name='status',
            field=models.CharField(choices=[('draft', 'Draft'), ('active', 'Active'), ('upcoming', 'Upcoming'), ('archived', 'Archive')], default='draft', max_length=10),
        ),
        migrations.AddField(
            model_name='course',
            name='thumbnail',
            field=models.FileField(blank=True, storage=apps.accounts.models.private_storage, upload_to=apps.organisations.models.thumbnail_path),
        ),
        migrations.AddField(
            model_name='course',
            name='updated_at',
            field=models.DateTimeField(auto_now=True),
        ),
        migrations.AddField(
            model_name='course',
            name='wizard_step',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='programme',
            name='category',
            field=models.CharField(blank=True, choices=[('energy_economics', 'Energy Economics'), ('energy_management', 'Energy Management'), ('petroleum_economics', 'Petroleum Economics'), ('oil_gas_management', 'Oil & Gas Management'), ('finance_investment', 'Finance & Investment'), ('leadership', 'Leadership and Management'), ('hse', 'Health, Safety & Environment'), ('other', 'Other')], max_length=30),
        ),
        migrations.AddField(
            model_name='programme',
            name='created_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='programme',
            name='description',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='programme',
            name='duration_unit',
            field=models.CharField(choices=[('minutes', 'Minutes'), ('hours', 'Hours'), ('days', 'Day(s)'), ('weeks', 'Week(s)'), ('months', 'Month(s)'), ('years', 'Year(s)')], default='hours', max_length=10),
        ),
        migrations.AddField(
            model_name='programme',
            name='duration_value',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='programme',
            name='has_package_price',
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='programme',
            name='instructor',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='programme',
            name='level',
            field=models.CharField(blank=True, choices=[('beginner', 'Beginner'), ('intermediate', 'Intermediate'), ('advanced', 'Advanced'), ('professional', 'Professional'), ('executive', 'Executive')], max_length=20),
        ),
        migrations.AddField(
            model_name='programme',
            name='objectives',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='programme',
            name='outcomes',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='programme',
            name='package_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='programme',
            name='pricing_basis',
            field=models.CharField(choices=[('per_learner', 'Per learner')], default='per_learner', max_length=20),
        ),
        migrations.AddField(
            model_name='programme',
            name='status',
            field=models.CharField(choices=[('draft', 'Draft'), ('active', 'Active'), ('upcoming', 'Upcoming'), ('archived', 'Archive')], default='draft', max_length=10),
        ),
        migrations.AddField(
            model_name='programme',
            name='thumbnail',
            field=models.FileField(blank=True, storage=apps.accounts.models.private_storage, upload_to=apps.organisations.models.thumbnail_path),
        ),
        migrations.AddField(
            model_name='programme',
            name='updated_at',
            field=models.DateTimeField(auto_now=True),
        ),
        migrations.AddField(
            model_name='programme',
            name='wizard_step',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.RunPython(copy_programmes_and_publish, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='course',
            name='programme',
        ),
        migrations.AddConstraint(
            model_name='course',
            constraint=models.UniqueConstraint(condition=models.Q(('code', ''), _negated=True), fields=('code',), name='unique_course_code'),
        ),
    ]
