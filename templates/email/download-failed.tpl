{% extends "mail_templated/base.tpl" %}

{% block subject %}
    [DEQAR] - A report file could not be downloaded (report {{ report_id }})
{% endblock %}

{% block html %}
    <h2>Dear Sender</h2>
    <p>DEQAR could not download the file{% if file_display_name %} <i>{{ file_display_name }}</i>{% endif %}
    for report {{ report_id }} from the URL you provided:<br/>
    <a href="{{ url }}">{{ url }}</a></p>

    <p><b>{{ explanation }}</b></p>

    <p>Please check that the URL is correct and publicly accessible, and update the report
    with a working URL or upload the file directly.</p>

    <hr/>
    <h4>Technical details</h4>
    <i>Report identifier in DEQAR:</i> {{ report_id }}<br/>
    <i>Report file identifier:</i> {{ report_file_id }}<br/>
    <i>Agency:</i> {{ agency_acronym }}<br/>
    <i>URL:</i> {{ url }}<br/>
    <i>Date:</i> {{ date }}<br/>
    <i>Error:</i> {{ technical_detail }}<br/>
{% endblock %}
