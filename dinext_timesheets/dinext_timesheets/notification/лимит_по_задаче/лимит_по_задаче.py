from dinext_common.email_localization import email_translator

def get_context(context):
	recipient = context["doc"].allocated_to
	return {"dinext_email_recipient": recipient, "email_translate": email_translator(recipient)}
