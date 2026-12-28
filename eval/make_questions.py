"""Source of the test set. Run to regenerate questions.json.

evidence: a pattern that must appear in one retrieved passage (from one of `docs`, if given).
Alternate rows go to 'tune' (used to set the cut-off) and 'heldout' (only ever reported).
"""
import json
from pathlib import Path

ANSWERABLE = [
    ("Which alpha-blockers are approved for BPH?", r"alfuzosin, doxazosin, silodosin, tamsulosin", None),
    ("Which alpha-blockers affect ejaculation the most?", r"tamsulosin and silodosin have the most", None),
    ("Why should an eye surgeon know a man is on an alpha-blocker?", r"floppy iris", None),
    ("What size of ureteric stone can be offered medical expulsive therapy?", r"distal ureteral stones", None),
    ("How common are kidney stones in American adults?", r"8\.8%|9\.3%|10\.1%", None),
    ("How does eating more salt change calcium in the urine?", r"40 mg/day", None),
    ("What wavelength does the TFL laser work at?", r"19[0-9]0\s?nm", None),
    ("When is cotrimoxazole suitable as first choice for a UTI?", r"20 percent|20\s?%", None),
    ("What is the usual dose of slow-release nitrofurantoin?", r"100 mg q12h", None),
    ("How does mirabegron relax the bladder?", r"β3-adreno", None),
    ("What dose of Botox is approved for OAB?", r"100\s?U", None),
    ("Among third-line OAB options, which cut incontinence episodes most at 12 weeks?", r"SNM (yielded|had|provided|showed)", None),
    ("What are long-term cure rates with tension-free vaginal tape?", r"up to 93%", None),
    ("Can a drug given before surgery prevent POUR?", r"alpha.blockers", ["PMC6354194"]),
    ("Do patients like coated catheters better than uncoated ones?", r"satisfaction", ["PMC9487088"]),
    ("What is the chance of cancer with a PSA between 4 and 10?", r"one in four|25%", None),
    ("Which second-generation androgen blocker was approved first?", r"enzalutamide in 2012|first FDA-approved second-generation", None),
    ("How much gemcitabine is put into the bladder?", r"2000 mg|2 g of gemcitabine|1 g", ["PMC10888316"]),
    ("How much does adding another treatment to a PDE5 inhibitor improve IIEF score?", r"1\.76", None),
    ("Name the PDE5 inhibitors approved for ED", r"sildenafil, tadalafil, vardenafil,? and avanafil", None),
    ("Which stent materials resist encrustation?", r"silicone? .{0,80}encrust|encrust.{0,80}silicon", None),
    ("PCNL or RIRS: which has the better stone-free rate?", r"stone-free.*PCNL|PCNL.*stone-free", ["PMC6383992"]),
    ("Do patients go home sooner after mini-PCNL?", r"hospitali[sz]ation|hospital stay", ["PMC9306366"]),
    ("Does prostate inflammation raise the risk of sudden urine blockage?", r"acute urinary retention", ["PMC11524144"]),
    ("Does the ureter really have three narrow points?", r"narrowing", ["PMC8096766"]),
    ("What does the peripheral zone look like on prostate MRI?", r"peripheral zone|\bPZ\b", ["PMC6558623"]),
    ("How sensitive is NMP22 BladderChek for recurrence?", r"NMP22.*(26%|11–58%)|11–58%", None),
    ("When was darolutamide approved?", r"2019", ["PMC9304354"]),
    ("How often do men need another operation after BPH surgery?", r"reoperation", ["PMC10665564"]),
    ("Is it helpful to combine tadalafil with tamsulosin for LUTS?", r"tamsulosin", ["PMC7140123"]),
    ("Which medicines are injected into the penis for ED?", r"alprostadil|papaverine", None),
    ("Which BPH procedures protect ejaculation?", r"ejaculat", ["PMC10813562"]),
    ("How effective is saw palmetto for an enlarged prostate?", r"saw palmetto|serenoa", ["PMC8659259"]),
    ("Why does suction help during flexible ureteroscopy?", r"suction", ["PMC10146070"]),
    ("Which structures support the female urethra?", r"urethra", ["PMC9865065", "PMC10525672"]),
    ("Which OAB medicine causes less dry mouth?", r"dry mouth", ["PMC6795617"]),
    ("Which bacterium causes most urine infections?", r"E(\.|scherichia) coli", ["PMC10145414", "PMC10341809", "PMC8188986", "PMC10414118"]),
    ("How often does surgical mesh for SUI or prolapse get infected?", r"0–8%|less than 1%", ["PMC6954150"]),
    ("What are the options when BCG stops working?", r"BCG.(unresponsive|refractory|failure)", ["PMC10888316", "PMC10272547"]),
    ("Does drinking more water prevent stones?", r"fluid|water intake|urine volume", ["PMC7146511", "PMC9914194", "PMC10889283"]),
]

# Not covered by the papers. Several are urology, which is the hard case.
UNANSWERABLE = [
    "What is the price of tamsulosin in India?",
    "What is the starting dose of insulin in type 2 diabetes?",
    "At what age should an undescended testis be operated on?",
    "Which inhaler is first line for asthma?",
    "What is the BEP chemotherapy schedule for testicular cancer?",
    "What was mirabegron's market share last year?",
    "How is hypospadias repaired in infants?",
    "What tacrolimus level is targeted after kidney transplant?",
    "How long should steroid cream be used for phimosis?",
    "Which antibiotic treats pneumonia at home?",
    "What is the shelf life of a double-J stent?",
    "What is the tiopronin dose for cystinuria?",
    "Who is the CEO of Cook Medical?",
    "How do migraine triptans work?",
    "Does varicocele repair improve sperm count?",
    "What commission do we pay distributors on stents?",
]


def rows():
    for i, (q, ev, docs) in enumerate(ANSWERABLE):
        yield {"question": q, "evidence": ev, "docs": docs, "split": ("tune", "heldout")[i % 2]}
    for i, q in enumerate(UNANSWERABLE):
        yield {"question": q, "evidence": None, "docs": None, "split": ("tune", "heldout")[i % 2]}


if __name__ == "__main__":
    out = Path(__file__).with_name("questions.json")
    out.write_text(json.dumps(list(rows()), indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(list(rows())), "questions")
