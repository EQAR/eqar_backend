import datetime
import logging

from celery.task import task
from django.conf import settings
from mail_templated import EmailMessage
import requests

from reports.models import ReportFile
from submissionapi.downloaders.report_downloader import ReportDownloader, RetryHTTPError, FileTooLarge, WrongFileType
from submissionapi.flaggers.report_flagger import ReportFlagger

logger = logging.getLogger(__name__)


def _explain_download_error(exc):
    """
    Return a plain-language explanation of a download error.
    """
    if isinstance(exc, FileTooLarge):
        return "The file is larger than the maximum allowed size of 100 MB."
    if isinstance(exc, WrongFileType):
        return "The URL did not return a PDF file. Please make sure the URL points directly to the PDF document."
    status = getattr(getattr(exc, 'response', None), 'status_code', None)
    if isinstance(exc, RetryHTTPError):
        return (f"The server hosting the file repeatedly returned an error (HTTP {status}). "
                "The download was retried several times and has now been given up.")
    if isinstance(exc, requests.HTTPError):
        if status == 404:
            return "The file was not found at this URL (HTTP 404)."
        if status in (401, 403):
            return f"Access to the file was denied by the server (HTTP {status}). The file needs to be publicly accessible."
        return f"The server hosting the file returned an error (HTTP {status})."
    if isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return "The server hosting the file could not be reached."
    return "An unexpected error occurred while downloading the file."


def _notify_download_problem(url, report_file_id, agency_acronym, exc):
    """
    Notify the submitter (admins in cc) when a report download has finally failed.
    Falls back to admins only if the report has no user with an email address.
    """
    try:
        report_file = ReportFile.objects.select_related(
            'report__updated_by', 'report__created_by'
        ).filter(pk=report_file_id).first()
        report = report_file.report if report_file else None

        submitter_email = None
        if report:
            submitter_email = next(
                (u.email for u in (report.updated_by, report.created_by) if u and u.email),
                None
            )

        admin_emails = [email for _, email in settings.ADMINS]
        if submitter_email:
            to, cc = [submitter_email], admin_emails
        else:
            to, cc = admin_emails, []

        context = {
            'report_id': report.id if report else None,
            'report_file_id': report_file_id,
            'file_display_name': report_file.file_display_name if report_file else '',
            'url': url,
            'agency_acronym': agency_acronym,
            'date': datetime.date.today().strftime("%Y-%m-%d"),
            'explanation': _explain_download_error(exc),
            'technical_detail': f"{exc.__class__.__name__}: {exc}",
        }

        message = EmailMessage('email/download-failed.tpl', context=context,
                               from_email=getattr(settings, "EMAIL_FROM", "backend@deqar.eu"),
                               to=to,
                               cc=cc)
        message.send(fail_silently=True)
    except Exception:
        logger.exception("Failed to send download failure notification for report_file %s.", report_file_id)


def _recheck_flag_for_report_file(report_file_id):
    try:
        report_file = ReportFile.objects.select_related('report').get(pk=report_file_id)
    except ReportFile.DoesNotExist:
        logger.warning("Cannot recheck flags: report_file %s does not exist.", report_file_id)
        return

    recheck_flag(report=report_file.report)


def _set_download_status(report_file_id, status):
    ReportFile.objects.filter(pk=report_file_id).update(download_status=status)


@task(name="download_file", bind=True, autoretry_for=(requests.exceptions.ConnectionError, RetryHTTPError), retry_backoff=60)
def download_file(self, url, report_file_id, agency_acronym):
    downloader = ReportDownloader(
        url=url,
        report_file_id=report_file_id,
        agency_acronym=agency_acronym
    )
    try:
        _set_download_status(report_file_id, ReportFile.DOWNLOAD_STATUS_PENDING)
        downloader.download()
        _set_download_status(report_file_id, ReportFile.DOWNLOAD_STATUS_SUCCESS)
    except Exception as exc:
        is_retryable = isinstance(exc, (requests.exceptions.ConnectionError, RetryHTTPError))
        retries_exhausted = not is_retryable
        if is_retryable and self.max_retries is not None:
            retries_exhausted = self.request.retries >= self.max_retries
        if retries_exhausted:
            _set_download_status(report_file_id, ReportFile.DOWNLOAD_STATUS_FAILED)
            _notify_download_problem(url, report_file_id, agency_acronym, exc)
        raise
    finally:
        try:
            _recheck_flag_for_report_file(report_file_id)
        except Exception:
            logger.exception("Failed to recheck flags for report_file %s.", report_file_id)


@task(name="send_submission_email")
def send_submission_email(response, institution_id_max, total_submission, agency_email, version='v2'):
    from_email = getattr(settings, "EMAIL_FROM", "backend@deqar.eu")
    cc = getattr(settings, "EMAIL_CC", "")
    total_accepted = len(response)
    total_rejected = total_submission-total_accepted

    institution_existing = 0
    institution_new = 0

    for resp in response:
        for inst in resp['submitted_report']['institutions']:
            if inst['id'] > institution_id_max:
                institution_new += 1
            else:
                institution_existing += 1

    context = {
        'response': response,
        'total_submission': total_submission,
        'total_accepted': total_accepted,
        'total_rejected': total_rejected,
        'institution_total': institution_new + institution_existing,
        'institution_new': institution_new,
        'institution_existing': institution_existing,
        'max_inst_id': institution_id_max,
        'date': datetime.date.today().strftime("%Y-%m-%d"),
        'agency_email': agency_email
    }

    message = EmailMessage('email/submission.tpl', context=context,
                           from_email=from_email,
                           to=[agency_email],
                           cc=cc)
    message.send()


@task(name="recheck_flag")
def recheck_flag(report, agency_email=None):
    report_flagger = ReportFlagger(report=report, agency_email=agency_email)
    report_flagger.check_and_set_flags()
