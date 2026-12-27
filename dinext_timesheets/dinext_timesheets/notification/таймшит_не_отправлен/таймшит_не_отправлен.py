from dinext_common.email_localization import email_translator

def get_context(context):
	return {"email_translate": email_translator(context["doc"].timesheet_from)}
