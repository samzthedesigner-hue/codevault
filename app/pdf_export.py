import os, textwrap
from fpdf import FPDF

def safe(text):
    return str(text).replace("\t","    ")

def wrapped(text,width=86):
    return textwrap.wrap(str(text),width=width,replace_whitespace=False,drop_whitespace=False,break_long_words=True,break_on_hyphens=False) or [""]

class CodePDF(FPDF):
    def __init__(self,batch_no,batch_total):
        super().__init__(orientation="P",unit="mm",format="A4")
        self.batch_no=batch_no; self.batch_total=batch_total
        regular="/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
        bold="/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
        if os.path.exists(regular) and os.path.exists(bold):
            self.add_font("DejaVu","",regular)
            self.add_font("DejaVu","B",bold)
            self.unicode_font=True
        else:
            self.unicode_font=False
        self.set_margins(12,15,12); self.set_auto_page_break(True,margin=15)
    def header(self):
        self.set_font("DejaVu" if self.unicode_font else "Courier","B",8); self.set_text_color(90,90,90)
        self.cell(0,5,f"CODEVAULT | SOURCE ARCHIVE | PART {self.batch_no:03d}/{self.batch_total:03d}",align="R",new_x="LMARGIN",new_y="NEXT")
        self.set_draw_color(190,190,190); self.line(12,13,198,13)
    def footer(self):
        self.set_y(-12); self.set_font("DejaVu" if self.unicode_font else "Courier","",8); self.set_text_color(100,100,100)
        self.cell(0,6,f"Page {self.page_no()}",align="C")

def compile_batches(entries,output_dir,batch_size=50):
    os.makedirs(output_dir,exist_ok=True)
    batch_size=max(1,min(batch_size,500))
    batches=[entries[i:i+batch_size] for i in range(0,len(entries),batch_size)]
    paths=[]
    for bidx,batch in enumerate(batches,1):
        pdf=CodePDF(bidx,len(batches)); pdf.add_page()
        pdf.set_font("Courier","B",15); pdf.set_text_color(0,0,0)
        pdf.multi_cell(0,8,"CODEVAULT SOURCE CODE COLLECTION",new_x="LMARGIN",new_y="NEXT")
        pdf.set_font("Courier","",9)
        summary=f"Part {bidx}/{len(batches)} | Entries {((bidx-1)*batch_size)+1}-{((bidx-1)*batch_size)+len(batch)} | {len(batch)} files"
        pdf.multi_cell(0,5,safe(summary),new_x="LMARGIN",new_y="NEXT")
        pdf.ln(3)
        for local_idx,item in enumerate(batch,1):
            global_idx=(bidx-1)*batch_size+local_idx
            pdf.set_fill_color(232,236,240); pdf.set_font("Courier","B",8)
            label=f"[{global_idx:04d}/{len(entries):04d}] {item['application']} | {item['language']}"
            pdf.multi_cell(0,6,safe(label),fill=True,new_x="LMARGIN",new_y="NEXT")
            pdf.set_font("Courier","",8)
            metadata=[f"Entry type: {item.get('record_kind','file')}",f"Platform: {item['platform']}",f"Repository: {item['repository']}",f"File: {item['path']}",f"Source: {item['source_url']}",f"Licence: {item.get('license') or 'Not declared in repository metadata'}"]
            for line in metadata:
                for part in wrapped(line,100):
                    pdf.multi_cell(0,4,safe(part),new_x="LMARGIN",new_y="NEXT")
            pdf.ln(1); pdf.set_font("Courier","",7)
            content=item.get("content","") or "[No text content returned]"
            for line in content.splitlines() or [""]:
                for part in wrapped(line,88):
                    pdf.multi_cell(0,3.4,safe(part),new_x="LMARGIN",new_y="NEXT")
            pdf.ln(5)
        path=os.path.join(output_dir,f"CodeVault_Source_Archive_{bidx:03d}.pdf")
        pdf.output(path); paths.append(path)
    return paths
