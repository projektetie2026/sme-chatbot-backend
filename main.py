import os
import re
import difflib
import uuid
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from google import genai
from supabase import create_client, Client

# 1. Ngarko variablat nga .env
load_dotenv()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

# 2. Konfiguro klientët e rinj
gemini_client = genai.Client(api_key=GEMINI_API_KEY)
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI()

# 3. Lejo CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Konteksti i Biznesit ---
SME_CONTEXT = """
Ti je një asistent virtual për një biznes të vogël/mesëm (SME) në Shqipëri.
Përgjigju shkurt, saktë, në mënyrë profesionale dhe vetëm në gjuhën shqipe.

Katalogu i Produkteve dhe Çmimeve:
- Shërbimi A: 5000 Lekë
- Shërbimi B: 8000 Lekë
- Produkti X: 1500 Lekë (Në gjendje)
- Produkti Y: 2500 Lekë (Nuk është në gjendje momentalisht)

Rregullore:
- Orari i punës: 08:00 - 17:00, e Hënë - e Premte.
- Dërgesat: Brenda Tiranës 200 Lekë, jashtë Tiranës 400 Lekë.
- Kthimet: Pranohen brenda 14 ditëve vetëm me faturë tatimore.
"""

class SMEChatbot:
    def __init__(self):
        self.trigger_words = {
            "ticket": ["problem", "prishur", "vonesë", "vonese", "defekt", "ankesë"],
            "handoff": ["operator", "njerëzor", "njerezor", "stafi", "menaxherin"],
            "help": ["ndihmë", "ndihme", "help", "menu", "opsione"]
        }
        self.faq_kb = {
            "orari": "Orari ynë i punës është 08:00 - 17:00, nga e Hëna në të Premte.",
            "dergesa": "Dërgesat brenda Tiranës kushtojnë 200 Lekë, ndërsa në rrethe 400 Lekë.",
            "kthimet": "Kthimet e produkteve pranohen brenda 14 ditëve me faturë."
        }

    def log_interaction(self, user_msg: str, bot_response: str, is_understood: bool):
        try:
            supabase.table('biseda_log').insert({
                "mesazhi_klientit": user_msg,
                "pergjigja_botit": bot_response,
                "e_kuptuar": is_understood
            }).execute()
        except Exception as e:
            print(f"Gabim në logimin në databazë: {e}")

    def create_ticket(self, message: str) -> str:
        ticket_id = f"TKT-{uuid.uuid4().hex[:6].upper()}"
        try:
            supabase.table('ankesa_log').insert({
                "ticket_id": ticket_id,
                "mesazhi": message
            }).execute()
            return f"Ankesa juaj u regjistrua me sukses! ID e ankesës: {ticket_id}. Stafi ynë do t'ju kontaktojë së shpejti."
        except Exception as e:
            print(f"Gabim i tiketes: {e}")
            return "Pati një problem teknikal në regjistrimin e ankesës. Ju lutem provoni përsëri."

    def track_order(self, message: str):
        match = re.search(r'(POR-\d{5}|#\d{5})', message, re.IGNORECASE)
        if match:
            order_id = match.group(1).upper()
            return f"Statusi për porosinë {order_id}: Në proçesim e sipër nga departamenti i logjistikës."
        return None

    def fuzzy_match_kb(self, message: str):
        words = message.lower().split()
        for word in words:
            matches = difflib.get_close_matches(word, self.faq_kb.keys(), n=1, cutoff=0.75)
            if matches:
                return self.faq_kb[matches[0]]
        return None

    def query_gemini(self, message: str) -> str:
        try:
            prompt = f"{SME_CONTEXT}\n\nPyetja e klientit: {message}\nPërgjigja:"
            response = gemini_client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt
            )
            return response.text.strip()
        except Exception as e:
            print(f"Gabim nga Gemini API: {e}")
            return None

    def process(self, message: str) -> str:
        msg_lower = message.lower()
        is_understood = True
        
        if any(word in msg_lower for word in self.trigger_words["help"]):
            response = "Mund t'ju ndihmoj me:\n1. Çmime/Produkte\n2. Gjurmim porosie (shkruani p.sh. POR-12345)\n3. Raportim problemi/ankese\n4. Lidhje me operator njerëzor"
        elif any(word in msg_lower for word in self.trigger_words["handoff"]):
            response = "Ju lutem prisni pak sekonda, po ju lidhim me operatorin e radhës..."
        elif any(word in msg_lower for word in self.trigger_words["ticket"]):
            response = self.create_ticket(message)
        elif self.track_order(message):
            response = self.track_order(message)
        elif self.fuzzy_match_kb(message):
            response = self.fuzzy_match_kb(message)
        else:
            llm_response = self.query_gemini(message)
            if llm_response:
                response = llm_response
            else:
                response = "Kërkoj ndjesë, nuk e procesova dot kërkesën tuaj. Shkruani 'ndihmë' për të parë opsionet."
                is_understood = False

        self.log_interaction(message, response, is_understood)
        return response

bot = SMEChatbot()

class ChatRequest(BaseModel):
    message: str

@app.post("/chat")
def chat_endpoint(request: ChatRequest):
    if not request.message or not request.message.strip():
        raise HTTPException(status_code=400, detail="Mesazhi nuk mund të jetë bosh.")
    
    reply = bot.process(request.message)
    return {"response": reply}