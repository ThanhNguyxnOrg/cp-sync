def normalize_newlines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def write_text(output, text):
    output.write(normalize_newlines(text).encode("utf-8"))
