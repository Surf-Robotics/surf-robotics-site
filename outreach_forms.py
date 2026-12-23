"""Question definitions for the public SURF Robotics outreach forms."""

RESPONSE_NOTE = "All responses may take as long as a week to be responded. We will reply to you to the email that you provided."

FORMS = {
    "reach-out": {
        "title": "Reach out",
        "subtitle": "Questions, sponsorship ideas, and outreach opportunities are welcome.",
        "questions": [
            {"name": "email", "label": "Email", "type": "email", "required": True},
            {"name": "purpose", "label": "What are you reaching out to us for?", "type": "checkbox", "required": True,
             "options": ["Sponsorship", "Outreach", "Question", "Other"]},
            {"name": "message", "label": "Please Type Your Question/Offer Below", "type": "textarea", "required": True},
        ],
    },
    "join": {
        "title": "Team application",
        "subtitle": "Tell us about yourself and how you would like to contribute.",
        "questions": [
            {"name": "email", "label": "Email", "type": "email", "required": True},
            {"name": "name", "label": "Name?", "type": "text", "required": True},
            {"name": "experience", "label": "Experience", "type": "checkbox", "required": True,
             "options": ["Hardware", "Software", "Outreach (fundraisers, sponsorships, etc.)", "Management (social media, finances, etc.)", "Other"]},
            {"name": "school", "label": "What School Do You Attend?", "type": "text", "required": True},
            {"name": "times", "label": "Times Available?", "type": "checkbox", "required": True,
             "options": ["Monday Afternoon", "Thursday Afternoon", "Saturday Afternoon", "Other"]},
            {"name": "grade", "label": "Grade?", "type": "radio", "required": True,
             "options": ["7", "8", "9", "10", "11", "12", "Other"]},
            {"name": "why", "label": "Why do you want to attend?", "type": "textarea", "required": True},
            {"name": "contribute", "label": "What can you contribute ?", "type": "textarea", "required": True},
            {"name": "laptop", "label": "Do you have a laptop running MacOS, Windows, or Linux?", "type": "radio", "required": True,
             "options": ["Yes", "No"]},
            {"name": "trial", "label": "Are you interested in a trial period ?", "type": "radio", "required": True,
             "options": ["Yes", "No"]},
            {"name": "heard", "label": "Where did you hear about us?", "type": "text", "required": True},
        ],
    },
    "request-address": {
        "title": "Request our address",
        "subtitle": "Tell us why you need our mailing or meeting address.",
        "questions": [
            {"name": "email", "label": "Email", "type": "email", "required": True},
            {"name": "purpose", "label": "What is the purpose for the address?", "type": "checkbox", "required": True,
             "options": ["Donation of Money", "Donation of Parts (e.g. gears)", "Writing a Letter to Us", "Other"]},
            {"name": "reason", "label": "What is the reason?", "type": "text", "required": True},
            {"name": "comments", "label": "Question or Comments?", "type": "text", "required": False},
        ],
        "note": "If you are trying to join the team, please use the Team Application.",
    },
}
