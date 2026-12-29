# -*- coding: utf-8 -*-
"""使用 Word COM 更新目录/域并导出 PDF。

用法:
    python scripts/finalize_docx.py <docx路径> [pdf路径]
"""
import os
import sys
import time

import pythoncom
import win32com.client


def main():
    docx = os.path.abspath(sys.argv[1])
    pdf = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.splitext(docx)[0] + ".pdf"
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    doc = word.Documents.Open(docx, ReadOnly=False, Visible=False)
    try:
        # 更新所有域（页眉页脚、页码等）
        try:
            doc.Fields.Update()
            for sec in doc.Sections:
                for hf in (sec.Headers, sec.Footers):
                    for item in hf:
                        item.Range.Fields.Update()
        except Exception as e:
            print("fields warn:", e)
        # 更新目录
        for i in range(1, doc.TablesOfContents.Count + 1):
            doc.TablesOfContents(i).Update()
        # 目录样式：小四宋体/TNR
        for style_id in (-20, -21, -22):
            try:
                st = doc.Styles(style_id)
                st.Font.Name = "Times New Roman"
                st.Font.NameFarEast = "宋体"
                st.Font.Size = 12
                st.Font.Bold = False
            except Exception as e:
                print("toc style warn:", style_id, e)
        for i in range(1, doc.TablesOfContents.Count + 1):
            doc.TablesOfContents(i).Update()
        # 再次更新所有域，保证页码一致
        doc.Fields.Update()
        doc.Save()
        doc.ExportAsFixedFormat(pdf, 17)  # wdExportFormatPDF
        print("saved pdf:", pdf)
    finally:
        try:
            doc.Close(False)
        except Exception as e:
            print("close warn:", e)
        try:
            word.Quit()
        except Exception as e:
            print("quit warn:", e)
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    main()