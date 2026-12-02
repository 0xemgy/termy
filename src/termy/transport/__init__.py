import logging

# python-can warns at import that its time stamps count from the start of the PC. That does not matter here.
logging.getLogger("can.pcan").addFilter(lambda record: "uptime library" not in record.getMessage())
