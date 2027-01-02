import os, textwrap, unicodedata
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

def _cover_images(output_dir):
    os.makedirs(output_dir,exist_ok=True)
    front=os.path.join(output_dir,"codevault_front_cover.png")
    back=os.path.join(output_dir,"codevault_back_cover.png")
    size=(1240,1754)
    regular="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    def font(path,n):
        try:return ImageFont.truetype(path,n)
        except:return ImageFont.load_default()
    # Front cover: deep-blue field, precise cyan circuitry and centered title.
    im=Image.new("RGB",size,(5,19,49)); d=ImageDraw.Draw(im)
    for y in range(size[1]):
        t=y/size[1]; col=(5+int(2*t),19+int(17*t),49+int(35*t))
        d.line((0,y,size[0],y),fill=col)
    for x in range(-400,1700,150):
        d.line((x,0,x+600,1754),fill=(15,58,112),width=3)
    d.rounded_rectangle((95,95,1145,1659),radius=42,outline=(40,145,235),width=5)
    d.ellipse((470,365,770,665),outline=(52,174,255),width=9)
    d.line((620,365,620,665),fill=(52,174,255),width=5)
    d.line((470,515,770,515),fill=(52,174,255),width=5)
    title=font(bold,112); sub=font(regular,58)
    d.text((620,850),"CODEVAULT",font=title,fill=(245,250,255),anchor="mm",stroke_width=1)
    d.text((620,970),"SOURCE CODE",font=sub,fill=(93,195,255),anchor="mm")
    d.line((330,1060,910,1060),fill=(55,157,236),width=5)
    d.text((620,1150),"A curated archive of software",font=font(regular,34),fill=(190,218,245),anchor="mm")
    im.save(front,optimize=True)
    # Back cover: matching blue, abstract connected-node/circuit artwork.
    im=Image.new("RGB",size,(4,17,43)); d=ImageDraw.Draw(im)
    d.rounded_rectangle((95,95,1145,1659),radius=42,outline=(40,145,235),width=5)
    nodes=[(250,360),(620,260),(990,410),(390,760),(820,790),(250,1190),(650,1390),(1030,1190)]
    links=[(0,1),(1,2),(0,3),(1,3),(1,4),(2,4),(3,4),(3,5),(4,5),(4,6),(4,7),(5,6),(6,7)]
    for a,b in links:d.line((*nodes[a],*nodes[b]),fill=(23,100,174),width=8)
    for x,y in nodes:
        d.ellipse((x-27,y-27,x+27,y+27),fill=(75,190,255),outline=(220,245,255),width=5)
        d.ellipse((x-10,y-10,x+10,y+10),fill=(5,26,62))
    d.text((620,1515),"CODEVAULT  •  SOURCE ARCHIVE",font=font(bold,31),fill=(165,211,246),anchor="mm")
    im.save(back,optimize=True)
    return front,back

def safe(text, unicode_font=True, supported_codepoints=None):
    text = unicodedata.normalize("NFC", str(text)).replace("\\t", "    ")
    if not unicode_font:
        return text.encode("latin-1", errors="replace").decode("latin-1")
    output = []
    for char in text:
        codepoint = ord(char)
        category = unicodedata.category(char)
        if char in "\\r\\n":
            output.append(char)
        elif category in {"Cc", "Cf", "Cs"}:
            continue
        elif codepoint > 0xFFFF or (supported_codepoints is not None and codepoint not in supported_codepoints):
            output.append(f"[U+{codepoint:04X}]")
        else:
            output.append(char)
    return "".join(output)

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
            try:
                from fontTools.ttLib import TTFont
                unicode_face = TTFont(regular, lazy=True)
                self.supported_codepoints = set(unicode_face.getBestCmap().keys())
                unicode_face.close()
            except Exception:
                self.supported_codepoints = None
        else:
            self.unicode_font=False
            self.supported_codepoints = None
        self.text_font = "DejaVu" if self.unicode_font else "Courier"
        self.set_margins(12,15,12); self.set_auto_page_break(True,margin=15)
    def header(self):
        if self.page_no()<=2:return
        self.set_font(self.text_font,"B",8); self.set_text_color(90,90,90)
        self.cell(0,5,f"CODEVAULT | SOURCE ARCHIVE | PART {self.batch_no:03d}/{self.batch_total:03d}",align="R",new_x="LMARGIN",new_y="NEXT")
        self.set_draw_color(190,190,190); self.line(12,13,198,13)
    def footer(self):
        if self.page_no()<=2:return
        self.set_y(-12); self.set_font(self.text_font,"",8); self.set_text_color(100,100,100)
        self.cell(0,6,f"Page {self.page_no()-2}",align="C")

def compile_batches(entries,output_dir,batch_size=50):
    os.makedirs(output_dir,exist_ok=True)
    front,back=_cover_images(output_dir)
    batch_size=max(1,min(batch_size,500))
    batches=[entries[i:i+batch_size] for i in range(0,len(entries),batch_size)]
    paths=[]
    for bidx,batch in enumerate(batches,1):
        pdf=CodePDF(bidx,len(batches))
        pdf.add_page(); pdf.image(front,x=0,y=0,w=210,h=297)
        pdf.add_page(); pdf.image(back,x=0,y=0,w=210,h=297)
        pdf.add_page()
        pdf.set_font(pdf.text_font,"B",15); pdf.set_text_color(0,0,0)
        pdf.multi_cell(0,8,"CODEVAULT SOURCE CODE COLLECTION",new_x="LMARGIN",new_y="NEXT")
        pdf.set_font(pdf.text_font,"",9)
        summary=f"Part {bidx}/{len(batches)} | Entries {((bidx-1)*batch_size)+1}-{((bidx-1)*batch_size)+len(batch)} | {len(batch)} files"
        pdf.multi_cell(0,5,safe(summary,pdf.unicode_font,pdf.supported_codepoints),new_x="LMARGIN",new_y="NEXT");pdf.ln(3)
        for local_idx,item in enumerate(batch,1):
            global_idx=(bidx-1)*batch_size+local_idx
            pdf.set_fill_color(232,236,240);pdf.set_font(pdf.text_font,"B",8)
            label=f"[{global_idx:04d}/{len(entries):04d}] {item['application']} | {item['language']}"
            pdf.multi_cell(0,6,safe(label,pdf.unicode_font,pdf.supported_codepoints),fill=True,new_x="LMARGIN",new_y="NEXT")
            pdf.set_font(pdf.text_font,"",8)
            metadata=[f"Entry type: {item.get('record_kind','file')}",f"Platform: {item['platform']}",f"Repository: {item['repository']}",f"File: {item['path']}",f"Source: {item['source_url']}",f"Licence: {item.get('license') or 'Not declared in repository metadata'}"]
            for line in metadata:
                for part in wrapped(line,100):pdf.multi_cell(0,4,safe(part,pdf.unicode_font,pdf.supported_codepoints),new_x="LMARGIN",new_y="NEXT")
            pdf.ln(1);pdf.set_font(pdf.text_font,"",7)
            content=item.get("content","") or "[No text content returned]"
            for line in content.splitlines() or [""]:
                for part in wrapped(line,88):pdf.multi_cell(0,3.4,safe(part,pdf.unicode_font,pdf.supported_codepoints),new_x="LMARGIN",new_y="NEXT")
            pdf.ln(5)
        path=os.path.join(output_dir,f"CodeVault_Source_Archive_{bidx:03d}.pdf")
        pdf.output(path);paths.append(path)
    return paths
