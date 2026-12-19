"use strict";
// Hindi screens. The app is written in English; when the user picks हिंदी this file swaps the
// text on screen for Hindi as it is drawn. Printed documents (the .doc panel) stay in English,
// because invoices go to customers and tax officers. Anything not in the list stays in English.

const LANG = localStorage.getItem("lang") === "hi" ? "hi" : "en";
document.documentElement.lang = LANG;

const HI = {
  // navigation
  "Dashboard": "डैशबोर्ड", "Sales": "बिक्री", "Purchases": "खरीद", "Business": "व्यापार", "Accounting": "हिसाब-किताब",
  "Invoices": "इनवॉइस (बिल)", "Quotes": "कोटेशन", "Credit notes": "क्रेडिट नोट", "Recurring": "हर महीने वाले बिल",
  "Bills": "खरीद बिल", "Debit notes": "डेबिट नोट", "Products & services": "सामान और सेवाएँ", "Banking": "बैंक",
  "Customers & vendors": "ग्राहक और सप्लायर", "Chart of accounts": "खातों की सूची", "Journal entries": "जर्नल एंट्री",
  "Reports": "रिपोर्ट", "Settings": "सेटिंग", "Switch business": "दूसरा व्यापार चुनें", "Sign out": "लॉग आउट",
  "Menu": "मेन्यू", "Table": "तालिका",

  // sign in
  "Sign in": "लॉग इन करें", "Create your account": "अपना खाता बनाएँ", "Create account": "खाता बनाएँ",
  "Create an account": "खाता बनाएँ", "Reset your password": "पासवर्ड बदलें", "Choose a new password": "नया पासवर्ड चुनें",
  "Name": "नाम", "Email": "ईमेल", "Password": "पासवर्ड", "Password (min 8 characters)": "पासवर्ड (कम से कम 8 अक्षर)",
  "New password": "नया पासवर्ड", "New password (min 8 characters)": "नया पासवर्ड (कम से कम 8 अक्षर)",
  "Email me a reset link": "ईमेल पर लिंक भेजें", "Save password": "पासवर्ड सेव करें", "Forgot password?": "पासवर्ड भूल गए?",
  "New here?": "नए हैं?", "Already have an account?": "पहले से खाता है?", "Back to sign in": "वापस लॉग इन पर",
  "Authentication code (or a recovery code)": "ऑथेंटिकेशन कोड (या रिकवरी कोड)", "Please sign in again": "कृपया फिर से लॉग इन करें",
  "Enter the code from your authenticator app": "ऑथेंटिकेटर ऐप का कोड डालें",

  // businesses
  "Your businesses": "आपके व्यापार", "Add a business": "व्यापार जोड़ें", "Create business": "व्यापार बनाएँ",
  "Business name": "व्यापार का नाम", "No businesses yet. Create your first one below.": "अभी कोई व्यापार नहीं है। नीचे पहला बनाएँ।",
  "Country": "देश", "State": "राज्य", "Base currency": "मुख्य मुद्रा", "Business details": "व्यापार की जानकारी",

  // common words and buttons
  "Save": "सेव करें", "Saved": "सेव हो गया", "Cancel": "रद्द करें", "Close": "बंद करें", "Delete": "हटाएँ", "Edit": "बदलें",
  "Create": "बनाएँ", "Send": "भेजें", "Apply": "लागू करें", "Back": "वापस", "Next": "आगे", "Yes": "हाँ", "No": "नहीं",
  "Change": "बदलें", "Run": "चलाएँ", "Review": "जाँचें", "Record": "दर्ज करें", "Import": "इम्पोर्ट", "Undo": "वापस लें",
  "Connect": "जोड़ें", "Disconnect": "हटाएँ", "Activate": "चालू करें", "Deactivate": "बंद करें", "Turn on": "चालू करें",
  "Turn off": "बंद करें", "Match": "मिलाएँ", "Matched": "मिल गया", "Loading…": "लोड हो रहा है…", "Choose…": "चुनें…",
  "None": "कोई नहीं", "All": "सभी", "Other": "अन्य", "Default": "डिफ़ॉल्ट", "Auto": "अपने आप", "Print / PDF": "प्रिंट / PDF",
  "Nothing here yet.": "अभी यहाँ कुछ नहीं है।", "Actions": "काम", "Action": "काम", "Status": "स्थिति", "Type": "प्रकार",
  "Date": "तारीख", "Due": "देय", "Due date": "देय तारीख", "Number": "नंबर", "Reference": "रेफ़रेंस", "Description": "विवरण",
  "Amount": "राशि", "Total": "कुल", "Subtotal": "उप-योग", "Tax": "टैक्स", "Rate": "रेट", "Qty": "मात्रा", "Price": "कीमत",
  "Balance": "बैलेंस", "Code": "कोड", "Unit": "इकाई", "Value": "मूल्य", "Item": "सामान", "Notes / terms": "नोट / शर्तें",
  "Note": "नोट", "Memo": "मेमो", "Method": "तरीका", "Source": "स्रोत", "From": "से", "To": "को", "When": "कब",
  "Address": "पता", "Street address": "पता", "City": "शहर", "Postal code": "पिन कोड", "Phone": "फ़ोन",
  "Currency": "मुद्रा", "Exchange rate": "विनिमय दर", "Role": "भूमिका", "User": "यूज़र", "Team": "टीम",
  "Created": "बनाया गया", "Reason": "कारण", "Every": "हर", "Search": "खोजें",

  // documents
  "Invoice": "इनवॉइस", "Quote": "कोटेशन", "Quotation": "कोटेशन", "Bill": "खरीद बिल", "Credit note": "क्रेडिट नोट",
  "Debit note": "डेबिट नोट", "Customer": "ग्राहक", "Vendor": "सप्लायर", "Party": "पार्टी",
  "New invoice": "नया इनवॉइस", "New quote": "नया कोटेशन", "New bill": "नया खरीद बिल", "New credit note": "नया क्रेडिट नोट",
  "New debit note": "नया डेबिट नोट", "Draft invoice": "ड्राफ़्ट इनवॉइस", "Draft bill": "ड्राफ़्ट खरीद बिल",
  "Draft credit note": "ड्राफ़्ट क्रेडिट नोट", "Draft debit note": "ड्राफ़्ट डेबिट नोट",
  "Invoice date": "इनवॉइस की तारीख", "Quote date": "कोटेशन की तारीख", "Bill date": "बिल की तारीख",
  "Credit note date": "क्रेडिट नोट की तारीख", "Debit note date": "डेबिट नोट की तारीख",
  "Due date (default +30 days)": "देय तारीख (अपने आप +30 दिन)", "Valid until (default +30 days)": "कब तक मान्य (अपने आप +30 दिन)",
  "Valid until": "कब तक मान्य", "Vendor bill #": "सप्लायर बिल नंबर", "Place of supply": "सप्लाई का स्थान",
  "Auto (from contact)": "अपने आप (ग्राहक से)", "Round total to nearest whole rupee": "कुल को पूरे रुपये में करें",
  "Round total to nearest whole unit": "कुल को पूरी इकाई में करें", "+ Add line": "+ लाइन जोड़ें", "Remove line": "लाइन हटाएँ",
  "Tax (estimate)": "टैक्स (अनुमान)", "Save draft": "ड्राफ़्ट सेव करें", "Save & approve": "सेव और मंज़ूर करें",
  "Save quote": "कोटेशन सेव करें", "Add at least one line": "कम से कम एक लाइन जोड़ें",
  "Approve": "मंज़ूर करें", "Delete draft": "ड्राफ़्ट हटाएँ", "Delete this draft?": "यह ड्राफ़्ट हटाएँ?", "Void": "रद्द (Void) करें",
  "Convert to invoice": "इनवॉइस में बदलें", "Mark accepted": "स्वीकार हुआ", "Mark declined": "मना हुआ",
  "Record receipt": "पैसा मिला दर्ज करें", "Record payment": "भुगतान दर्ज करें", "Record refund": "रिफ़ंड दर्ज करें",
  "Record refund received": "मिला रिफ़ंड दर्ज करें", "Apply to invoice": "इनवॉइस पर लागू करें", "Apply to bill": "बिल पर लागू करें",
  "Online payment link": "ऑनलाइन पेमेंट लिंक", "Online payment links": "ऑनलाइन पेमेंट लिंक", "Email again": "फिर से ईमेल करें",
  "Transport / e-way bill": "ट्रांसपोर्ट / ई-वे बिल", "E-way bill JSON": "ई-वे बिल JSON", "e-Invoice JSON": "ई-इनवॉइस JSON",
  "Approved and posted to the ledger": "मंज़ूर हो गया, खाते में दर्ज", "Voided": "रद्द हो गया", "Payments": "भुगतान",
  "Payment recorded": "भुगतान दर्ज हो गया", "Payment voided": "भुगतान रद्द हुआ", "Void this payment?": "यह भुगतान रद्द करें?",
  "Payment link copied": "पेमेंट लिंक कॉपी हो गया", "Credit applied": "क्रेडिट लागू हो गया", "Amount due": "बाकी राशि",
  "Credit remaining": "बचा क्रेडिट", "Paid": "चुकाया", "Refunded": "रिफ़ंड किया", "Credits applied": "लगाए गए क्रेडिट",
  "Round off": "राउंड ऑफ़", "Reverse charge": "रिवर्स चार्ज", "Against": "किसके बदले", "Subject (optional)": "विषय (ज़रूरी नहीं)",
  "Message (optional)": "संदेश (ज़रूरी नहीं)", "Journal entry:": "जर्नल एंट्री:", "view posting": "एंट्री देखें",
  "Converted to": "बदला गया:", "Created from a": "बना है:", "recurring schedule": "हर महीने वाला शेड्यूल",
  "Add a customer first.": "पहले ग्राहक जोड़ें।", "Add a vendor first.": "पहले सप्लायर जोड़ें।", "Add contact": "ग्राहक/सप्लायर जोड़ें",
  "None (general credit)": "कोई नहीं (सामान्य क्रेडिट)", "No TDS": "TDS नहीं", "No TCS": "TCS नहीं", "No tax": "कोई टैक्स नहीं",
  "TDS section": "TDS धारा", "TDS rate %": "TDS रेट %", "TCS rate %": "TCS रेट %", "TCS (income tax, s.206C)": "TCS (इनकम टैक्स, धारा 206C)",
  "Deposit to": "किस खाते में जमा", "Paid from": "किस खाते से दिया", "Bank / cash / card": "बैंक / नकद / कार्ड",
  "Cash": "नकद", "Card": "कार्ड", "Bank transfer": "बैंक ट्रांसफ़र", "Check": "चेक",
  "TDS deducted by customer (optional)": "ग्राहक ने काटा TDS (ज़रूरी नहीं)",
  "GST TCS deducted by e-commerce operator (optional)": "ई-कॉमर्स ऑपरेटर ने काटा GST TCS (ज़रूरी नहीं)",

  // WhatsApp sharing
  "WhatsApp": "WhatsApp पर भेजें", "Customer link": "ग्राहक के लिए लिंक", "Copy link": "लिंक कॉपी करें",
  "Stop sharing": "शेयर बंद करें", "Link copied": "लिंक कॉपी हो गया", "Link turned off": "लिंक बंद हो गया",
  "Stop sharing? The old link will stop working.": "शेयर बंद करें? पुराना लिंक काम नहीं करेगा।",
  "No phone number saved for this customer: choose the chat in WhatsApp": "इस ग्राहक का फ़ोन नंबर नहीं है: WhatsApp में चैट चुनें",

  // statuses (tabs and badges)
  "all": "सभी", "draft": "ड्राफ़्ट", "open": "बाकी", "partial": "आंशिक", "overdue": "देर हो गई", "paid": "चुकाया",
  "void": "रद्द", "sent": "भेजा", "accepted": "स्वीकार", "declined": "मना", "converted": "बदला गया",
  "active": "चालू", "inactive": "बंद", "reversed": "उलटा गया", "stopped": "रुका",

  // contacts
  "Contacts": "ग्राहक और सप्लायर", "New contact": "नया ग्राहक/सप्लायर", "No contacts yet.": "अभी कोई ग्राहक/सप्लायर नहीं।",
  "Contact saved": "सेव हो गया", "Payment terms (days)": "भुगतान की अवधि (दिन)", "Opening balance": "शुरुआती बैलेंस",
  "Customers": "ग्राहक", "Vendors": "सप्लायर", "Kind": "प्रकार", "PAN": "PAN", "Tax ID": "टैक्स ID",

  // items
  "New item": "नया सामान", "No items yet.": "अभी कोई सामान नहीं।", "Item saved": "सामान सेव हो गया", "Sale price": "बिक्री कीमत",
  "Purchase price": "खरीद कीमत", "On hand": "स्टॉक में", "Reorder at": "कब फिर मँगाएँ", "Reorder level": "कम स्टॉक की सीमा",
  "Low stock": "कम स्टॉक", "Stock": "स्टॉक", "Adjust stock": "स्टॉक ठीक करें", "Stock adjusted": "स्टॉक ठीक हो गया",
  "Stock item (track quantity)": "स्टॉक वाला सामान (मात्रा गिनें)", "Non-stock product": "बिना स्टॉक का सामान",
  "Service": "सेवा", "Avg cost": "औसत लागत", "Stock value": "स्टॉक का मूल्य", "SKU / code": "SKU / कोड",
  "Income account": "आय खाता", "Expense account": "खर्च खाता", "pcs, kg, hrs": "पीस, किलो, घंटे",

  // banking and accounts
  "Bank account": "बैंक खाता", "Import statement": "स्टेटमेंट इम्पोर्ट करें", "Import bank statement": "बैंक स्टेटमेंट इम्पोर्ट करें",
  "Money in": "पैसा आया", "Money out": "पैसा गया", "Auto-match": "अपने आप मिलाएँ", "Bank rules": "बैंक नियम",
  "Reconcile": "मिलान करें", "Account": "खाता", "Add account": "खाता जोड़ें", "Assets": "संपत्ति", "Liabilities": "देनदारी",
  "Equity": "पूँजी", "Income": "आय", "Expenses": "खर्च", "Debit": "डेबिट", "Credit": "क्रेडिट",
  "New journal entry": "नई जर्नल एंट्री", "Post entry": "एंट्री दर्ज करें",

  // reports
  "Profit & Loss": "लाभ-हानि", "Balance Sheet": "बैलेंस शीट", "Trial Balance": "ट्रायल बैलेंस", "Cash Flow": "कैश फ़्लो",
  "General Ledger": "खाता बही", "Net profit": "शुद्ध लाभ", "Gross profit": "सकल लाभ", "Receivables": "लेना बाकी",
  "Payables": "देना बाकी", "Total income": "कुल आय", "Total expenses": "कुल खर्च", "Sales register": "बिक्री रजिस्टर",
  "Cash & bank": "नकद और बैंक", "Nothing outstanding": "कुछ बाकी नहीं",

  // settings
  "Change password": "पासवर्ड बदलें", "Current password": "मौजूदा पासवर्ड", "Password changed": "पासवर्ड बदल गया",
  "Your sign-in security": "लॉग इन सुरक्षा", "Sign out on all devices": "सभी डिवाइस से लॉग आउट",
  "Add member": "सदस्य जोड़ें", "Member added": "सदस्य जुड़ गया", "Audit log": "बदलावों का रिकॉर्ड",
  "Viewer (read-only)": "सिर्फ़ देखने वाला", "Accountant": "अकाउंटेंट", "Admin": "एडमिन",
  // more screens
  "Reverse charge: customer pays the GST": "रिवर्स चार्ज: GST ग्राहक देगा", "Reverse charge: we pay the GST": "रिवर्स चार्ज: GST हम देंगे",
  "Location": "जगह", "Active": "चालू", "To review": "जाँचना बाकी", "Excluded": "छोड़े गए", "Add rule": "नियम जोड़ें",
  "Nothing to review. Import a CSV or OFX statement from your bank to get started.": "जाँचने को कुछ नहीं। शुरू करने के लिए बैंक का CSV या OFX स्टेटमेंट इम्पोर्ट करें।",
  "When a statement description contains the text, Auto-match records it to the account automatically.": "स्टेटमेंट के विवरण में यह शब्द हो तो \"अपने आप मिलाएँ\" उसे इस खाते में दर्ज कर देगा।",
  "Save what you sell or buy once, then pick it on invoices and bills. Stock items track quantity and value (weighted-average cost).": "जो सामान बेचते या खरीदते हैं उसे एक बार सेव करें, फिर इनवॉइस और बिल में चुनें। स्टॉक वाले सामान की मात्रा और मूल्य अपने आप गिना जाता है।",
  "GST Summary": "GST सारांश", "E-way bills": "ई-वे बिल", "Bank Reconciliation": "बैंक मिलान",
  "Email (shown on invoices, used for replies)": "ईमेल (इनवॉइस पर दिखेगा)", "PIN code": "पिन कोड",
  "Lock books up to (closing date)": "इस तारीख तक खाते लॉक करें",
  "After you lock a date, nobody can post, edit or void transactions on or before it. Use this after filing returns or closing a month.": "तारीख लॉक करने के बाद उस दिन तक की कोई एंट्री बदली या रद्द नहीं हो सकती। रिटर्न भरने या महीना बंद करने के बाद इसका उपयोग करें।",
  "Two-step sign-in is": "दो-चरण लॉग इन:", "off": "बंद", "on": "चालू", "Turn on two-step sign-in": "दो-चरण लॉग इन चालू करें",
  "Turn off two-step sign-in": "दो-चरण लॉग इन बंद करें", "GST rates": "GST रेट", "Sales tax rates": "सेल्स टैक्स रेट",
  "Rate %": "रेट %", "Add rate": "रेट जोड़ें",
  "Intra-state sales split into CGST + SGST automatically. Inter-state sales and exports use IGST.": "राज्य के अंदर बिक्री पर CGST + SGST अपने आप लगता है। दूसरे राज्य या निर्यात पर IGST।",
  "Online payments": "ऑनलाइन भुगतान", "not connected": "जुड़ा नहीं", "connected": "जुड़ा है",
  "Connect your own Razorpay or Stripe account. Customers pay through a link on the invoice and the payment is recorded automatically. Fees are charged by the provider.": "अपना Razorpay या Stripe खाता जोड़ें। ग्राहक इनवॉइस के लिंक से भुगतान करेंगे और भुगतान अपने आप दर्ज होगा। फ़ीस कंपनी लेती है।",
  "The person must create an account first.": "उस व्यक्ति को पहले खाता बनाना होगा।", "Close the financial year": "वित्त वर्ष बंद करें",
  "Moves the year's profit or loss into retained earnings and locks the books up to the year end. You can reverse the closing entry from Journal entries if needed.": "साल का लाभ या हानि रिटेन्ड अर्निंग्स में जाएगा और साल के अंत तक खाते लॉक होंगे। ज़रूरत हो तो जर्नल एंट्री से इसे उलट सकते हैं।",
  "Close year": "साल बंद करें", "Download PDF / Print": "PDF डाउनलोड / प्रिंट", "Pay online": "ऑनलाइन भुगतान करें",
  "Link not available": "लिंक उपलब्ध नहीं", "Ask the business to send it again.": "दुकानदार से फिर से भेजने को कहें।",
  "This link is not valid or has been turned off": "यह लिंक सही नहीं है या बंद कर दिया गया है", "EIN (optional)": "EIN (ज़रूरी नहीं)", "GSTIN (optional)": "GSTIN (ज़रूरी नहीं)",
  "We set up a chart of accounts and tax rates for your country automatically. US businesses use a January fiscal year; Indian businesses use April to March.": "हम आपके देश के लिए खाते और टैक्स रेट अपने आप बना देते हैं। भारत में वित्त वर्ष अप्रैल से मार्च होता है।",

  // vouchers and stock
  "Vouchers": "वाउचर", "Payment voucher": "पेमेंट वाउचर (भुगतान)", "Receipt voucher": "रसीद वाउचर (प्राप्ति)",
  "Contra voucher": "कॉन्ट्रा वाउचर (नकद ↔ बैंक)", "+ Payment voucher": "+ पेमेंट वाउचर", "+ Receipt voucher": "+ रसीद वाउचर",
  "+ Contra voucher": "+ कॉन्ट्रा वाउचर", "New payment voucher": "नया पेमेंट वाउचर", "New receipt voucher": "नया रसीद वाउचर",
  "New contra voucher": "नया कॉन्ट्रा वाउचर", "Paid from": "किस खाते से दिया", "Paid to (optional)": "किसको दिया (ज़रूरी नहीं)",
  "Paid to": "किसको दिया", "Paid for": "किस चीज़ का भुगतान", "Received into": "किस खाते में आया",
  "Received from (optional)": "किससे मिला (ज़रूरी नहीं)", "Received from": "किससे मिला", "Received for": "किस चीज़ का पैसा",
  "Mode": "माध्यम", "UPI": "UPI", "Cheque": "चेक", "Cheque / UTR / reference": "चेक / UTR / रेफ़रेंस", "Narration": "विवरण (नैरेशन)",
  "Narration:": "विवरण:", "Save voucher": "वाउचर सेव करें", "Particulars": "विवरण", "Type": "प्रकार", "Cash / bank": "नकद / बैंक",
  "Party / particulars": "पार्टी / विवरण", "Prepared by": "बनाने वाला", "Receiver's signature": "लेने वाले के हस्ताक्षर",
  "Paid by": "देने वाला", "Checked by": "जाँचने वाला", "Authorised signatory": "अधिकृत हस्ताक्षर", "open voucher": "वाउचर खोलें",
  "Expenses": "खर्च", "Liabilities": "देनदारी", "Capital": "पूँजी", "e.g. December rent": "जैसे दिसंबर का किराया",
  "Money paid or received without a bill or invoice: rent, electricity, wages, advances, cash deposited in the bank. For a supplier's bill use": "बिना बिल या इनवॉइस के दिया या मिला पैसा: किराया, बिजली, मज़दूरी, एडवांस, बैंक में नकद जमा। सप्लायर के बिल के लिए देखें",
  "; for a sale use": "; बिक्री के लिए देखें",
  "Advance to a supplier: choose": "सप्लायर को एडवांस: चुनें", "Advance from a customer: choose": "ग्राहक से एडवांस: चुनें",
  "(or Accounts Payable) and pick the supplier above. Paying a supplier's bill? Open the bill and use": "और ऊपर सप्लायर चुनें। सप्लायर का बिल चुका रहे हैं? बिल खोलें और यह दबाएँ:",
  "(or Accounts Receivable) and pick the customer above. Money for an invoice? Open the invoice and use": "और ऊपर ग्राहक चुनें। इनवॉइस का पैसा है? इनवॉइस खोलें और यह दबाएँ:",
  "instead.": "",
  "Cash deposited in the bank: From = Cash, To = Bank. Cash withdrawn: From = Bank, To = Cash.": "बैंक में नकद जमा: कहाँ से = नकद, कहाँ = बैंक। बैंक से नकद निकाला: कहाँ से = बैंक, कहाँ = नकद।",
  "Stock": "स्टॉक", "New stock item": "नया स्टॉक सामान", "Stock items": "स्टॉक वाले सामान", "Avg cost": "औसत लागत",
  "Total stock value": "कुल स्टॉक मूल्य", "reorder": "फिर मँगाएँ", "No stock items yet.": "अभी कोई स्टॉक वाला सामान नहीं।",
  "Tap an item to see its movements or use": "सामान पर टैप करें, उसका आना-जाना देखें या दबाएँ",
  ". Stock goes up with bills and down with invoices when you pick the item on the line.": "। बिल और इनवॉइस में सामान चुनने पर स्टॉक अपने आप बढ़ता-घटता है।",
  "Stock goes up with bills and down with invoices when you pick the item on the line.": "बिल और इनवॉइस में सामान चुनने पर स्टॉक अपने आप बढ़ता-घटता है।",
  "Add an item with type": "सामान जोड़ें, प्रकार चुनें", ", then enter its opening stock with": ", फिर शुरुआती स्टॉक डालें:",
  ". Pick the item on invoices and bills and the stock updates itself.": "। इनवॉइस और बिल में सामान चुनें, स्टॉक अपने आप ठीक रहेगा।",
};

// Text built from parts, e.g. "← Invoices" or "INV-0001 approved".
const HI_PATTERNS = [
  [/^← (.+)$/, (m, t) => `← ${t(m[1])}`],
  [/^(Income|Expenses|Net profit) \(this FY\)$/, (m, t) => `${t(m[1])} (इस वित्त वर्ष)`],
  [/^Overdue invoices \((\d+)\)$/, (m) => `देर वाले इनवॉइस (${m[1]})`],
  [/^Fiscal year started (.+)\.$/, (m) => `वित्त वर्ष ${m[1]} से शुरू।`],
  [/^(.+): (Profit & Loss|Balance Sheet|Trial Balance|Cash Flow|General Ledger)$/, (m, t) => `${m[1]}: ${t(m[2])}`],
  [/^Exchange rate: (.+)$/, (m) => `विनिमय दर: ${m[1]}`],
  [/^Shared by (.+)\. Made with Ledger\.$/, (m) => `${m[1]} द्वारा भेजा गया।`],
  [/^(.+) approved$/, (m) => `${m[1]} मंज़ूर हो गया`],
  [/^(.+) saved$/, (m) => `${m[1]} सेव हो गया`],
  [/^Sent to (.+)$/, (m) => `${m[1]} को भेज दिया`],
  [/^Email (\S+-\d+)$/, (m) => `${m[1]} ईमेल करें`],
  [/^Edit (\S+-\d+)$/, (m) => `${m[1]} बदलें`],
  [/^Void (.+)\? A reversing journal entry will be posted\.$/, (m) => `${m[1]} रद्द करें? इसकी उलटी एंट्री दर्ज होगी।`],
];

function tr(text) {
  const key = text.trim();
  if (!key) return text;
  let out = HI[key];
  if (out === undefined) {
    for (const [re, fn] of HI_PATTERNS) {
      const m = key.match(re);
      if (m) { out = fn(m, (s) => HI[s] ?? s); break; }
    }
  }
  return out === undefined ? text : text.replace(key, out);
}
const SKIP = ".doc, [data-no-i18n], script, style, textarea";
function translate(root) {
  if (root.nodeType === Node.TEXT_NODE) {
    const p = root.parentElement;
    if (p && !p.closest(SKIP)) { const t = tr(root.nodeValue); if (t !== root.nodeValue) root.nodeValue = t; }
    return;
  }
  if (root.nodeType !== Node.ELEMENT_NODE || root.closest(SKIP)) return;
  const els = [root, ...root.querySelectorAll("[placeholder], [title], [aria-label]")];
  for (const el of els) {
    if (el.closest(SKIP)) continue;
    for (const a of ["placeholder", "title", "aria-label"]) {
      const v = el.getAttribute(a);
      if (v) { const t = tr(v); if (t !== v) el.setAttribute(a, t); }
    }
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) translate(n);
}

if (LANG === "hi") {
  const nativeConfirm = window.confirm.bind(window);
  window.confirm = (msg) => nativeConfirm(tr(String(msg)));
  new MutationObserver((list) => {
    for (const m of list) {
      if (m.type === "characterData") translate(m.target);
      else m.addedNodes.forEach(translate);
    }
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
}

// The हिंदी / English switch: any element with data-lang-toggle.
function langToggle() {
  return `<button type="button" class="lang-switch no-print" data-lang-toggle data-no-i18n lang="${LANG === "hi" ? "en" : "hi"}">${LANG === "hi" ? "English" : "हिंदी"}</button>`;
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-lang-toggle]")) return;
  localStorage.setItem("lang", LANG === "hi" ? "en" : "hi");
  location.reload();
});
