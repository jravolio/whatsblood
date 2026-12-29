"""The 64 invented chats, their hand-written recent messages and the planted search markers.

Tail notation, oldest line first:
  > text       from the archive owner
  < text       from the other person in a direct chat
  Name: text   from a group member
  (12m) (3h) (2d) (0)   gap before the line; (0) shares the previous timestamp
  <DELETED     a deleted message from the other person
  <VOICE       the voice note, whose body is VOICE_TRANSCRIPT

MARKERS holds (chat, date, lines) entries inserted whole into the older history.
"""

VOICE_TRANSCRIPT = (
    "Hey, it's me. I'm just walking back from the market, so sorry about the noise. "
    "I found the good bread, and that soft cheese you finished by yourself last time. "
    "When you land on Thursday, skip the metro and take a taxi up the hill. "
    "Ring the bottom bell twice, because the top one is still broken. "
    "Okay, that's everything. Safe flight, and text me when you're on the ground."
)


class Chat:
    def __init__(self, id, title, ends, tags, share, tail, members=(), unread=0, since="2023-02-01",
                 count=None, restricted=0, gap=None):
        self.id, self.title, self.ends, self.tags, self.share = id, title, ends, tags.split(), share
        self.tail, self.members, self.unread, self.since = tail, list(members), unread, since
        self.count, self.restricted, self.gap = count, restricted, gap
        self.kind = "group" if members else "direct"


CHATS = [
    Chat(1, "Marina Costa", "2026-12-28 17:20", "close close close friend pt", 0, count=9400, since="2022-09-10", tail="""
< Okay, important question. Sofa bed, or the little room with the terrible curtains?
> Curtains. I've missed them
< They've missed you too. I washed them and they somehow got uglier
> What time does everyone else get in?
< Tomás is already here, obviously. Zoë lands Wednesday night, Łukasz and Priya are Thursday afternoon
> I'm Thursday too, 14:20 if the connection behaves
< Then you beat them by an hour and you can help me carry chairs
> I knew there was a catch
< Há sempre um catch
(5h) > Do you need me to bring anything?
< That mustard from last time. And yourself, de preferência inteiro
> One jar or two?
< Tomás eats it with a spoon. Three
(14h) < Bom dia! I counted plates and we are nine people with seven plates
> Two of us can eat off the chopping board like artists
< You're volunteering, I'm writing it down
> Is your mum still coming for New Year's Eve?
< Only until ten. She says fireworks are for people with no imagination
> I love her
< She asked if you still don't know how to peel an orange
> It was one time
< She tells it at parties
(3h) > Weather says rain on Friday
< Weather says that every Friday. We'll do the long lunch inside and walk on Saturday
> Sintra on Saturday, or is that too ambitious?
< Sintra yes, but the early train. If we leave at eleven it's just us and four hundred umbrellas
> I'll set an alarm and resent you
< Combinado
(18h) < I'm making the caldo verde on Thursday so it can sit overnight. Do not let me forget the chouriço
> Chouriço. Thursday. Got it
< And I found your grey scarf! It was inside the piano
> Inside the piano??
< I don't ask questions in this house anymore
(2h) > Checked in. Window seat, row 21
< Look out on the left when you come in, you can almost see my roof
> I'll wave
< I'll be the one on the terrace with a tablecloth, waving like it's 1940
(1h) > Do I take the metro from the airport, or is there an easier way up?
< Wait, I'm carrying things, I'll send you a voice note
(6m) <VOICE
(4m) > The cheese was a team effort and you know it
< There were two of us and I had one slice
(0) < One. Slice.
> No comment. Taxi up the hill, bottom bell, twice
"""),
    Chat(2, "Lisbon weekend", "2026-12-28 17:14", "trip", 0, count=22600, unread=6, since="2022-10-03",
         members=["Marina Costa", "Tomás Ferreira", "Zoë Lindqvist", "Łukasz Nowak", "Priya Raman", "Chloé Dubois", "Søren Dahl"], tail="""
Marina Costa: Final headcount for Thursday night is nine, including my mother, who leaves at ten and must be obeyed until then
Zoë Lindqvist: I'm landing Wednesday at 22:50, so please nobody wait up
Tomás Ferreira: I'll wait up. I have nothing else going on
> Thursday 14:20 for me
Priya Raman: Łukasz and I are both around 15:30, we'll share a taxi
Łukasz Nowak: I have one small bag and one large cheese
Marina Costa: Why is everyone bringing cheese
(2h) Søren Dahl: Did the flat in Graça confirm the late key?
Zoë Lindqvist: Yes, Fernanda is leaving it in the box by the door. I have the code
> Does the flat have a hairdryer? Asking for Tomás
Tomás Ferreira: This is my natural volume
(16h) Chloé Dubois: My train from Porto gets in at 11:05 on Thursday. Who wants a coffee before the chaos?
Marina Costa: Me. Desperately
Chloé Dubois: Santa Apolónia, I'll be the one with too many scarves
> Can we agree on Saturday? Marina and I were thinking Sintra on the early train
Łukasz Nowak: Define early
Marina Costa: 8:41
Łukasz Nowak: That's not a time, that's a punishment
Priya Raman: I'm in. We can sleep on the train
Søren Dahl: In. I'll bring the thermos
> 8:41 it is. Łukasz, I'll call you at 7:30
(3h) Zoë Lindqvist: Has anyone booked anywhere for Friday lunch? Half the city will be closed
Tomás Ferreira: My cousin's place in Alfama is open from one. I asked for a table for eight
> Tomás, you're a hero
(38m) Marina Costa: Who has the big speaker?
Søren Dahl: It's in my suitcase already
(0) Priya Raman: Søren has it, I saw the photo
Chloé Dubois: Please, one hour of music that isn't Tomás's uncle's band
Tomás Ferreira: They're very respected in Setúbal
Łukasz Nowak: So it's settled, uncle's band until midnight
"""),
    Chat(3, "Dr. Ingrid Solberg", "2026-12-09 11:05", "private", 0, count=160, since="2024-02-12", restricted=1, tail="""
< Our next session is on the 13th of January at 10:00, if that still suits you
> It does, thank you
< Rest over the holidays. The notebook can wait
"""),
    Chat(4, "Yuki Tanaka", "2026-12-27 21:48", "friend", 0, count=2900, since="2023-04-02",
         gap=("2026-07-30", "2026-10-21"), tail="""
< I set up the new phone and I think the whole summer is missing from our chat
> Same here. It jumps from the ferry straight to October
< So nobody can prove who lost the paddle
> Convenient for you
< Very. How is the packing?
> One bag, three jars of mustard, zero trousers so far
< Bring trousers. Lisbon has standards
"""),
    Chat(5, "Marina Costa", "2026-12-22 18:12", "ceramics", 0, count=140, since="2025-09-04", tail="""
< Hello, it's Marina from the ceramics studio. Your two bowls and the blue jug came out of the kiln today
> Oh, great! Did the glaze survive?
< The jug is beautiful. One bowl has a small crack, but I think it will hold soup
> Cracked soup bowl is very much my style
< We're closed from the 24th and open again on the 7th of January. I'll keep them on the shelf with your name
> Perfect, I'll come by on the 8th. Happy holidays!
< Happy holidays, and thank you for sweeping up last week
"""),
    Chat(6, "Tomás Ferreira", "2026-12-28 16:52", "friend friend friend pt", 5200, """
< Don't tell Marina, but I broke the corkscrew
> Which one?
< The good one. The one from her grandfather
> Tomás
< I found the same model in a shop near the Rossio station. I'm going tomorrow at ten
> I know nothing. I was never here
< And could you bring a bottle opener, just in case
> Already in the bag
"""),
    Chat(7, "Hollow Lane", "2026-12-28 16:31", "family", 6100, unread=2, since="2022-08-20",
         members=["Mum", "Dad", "Nora", "Uncle Frank"], tail="""
Nora: Who left a whole trifle in my fridge
Dad: It's a gift
Nora: It's a responsibility
> I had two bowls before I left, I've done my part
Mum: Has everyone got their own Tupperware back? I have four lids and no boxes
Uncle Frank: I have boxes
(41m) Mum: Safe travels on Thursday, love. Text when you land, not three days later
Dad: Take the big coat
"""),
    Chat(8, "Priya Raman", "2026-12-28 15:47", "friend friend work", 4300, """
< Are we doing presents on Thursday or is that a trap?
> Marina said no presents, which means small presents
< I got her a tiny brass frog
> She's going to put it in charge of the kitchen
< That was my thinking exactly
> See you at arrivals? I'll wait for you two if my bag is slow
< Your bag is always slow. See you there
"""),
    Chat(9, "14 Harbour Street", "2026-12-28 15:20", "neighbours", 3100, unread=3, since="2023-06-11",
         members=["Gareth Llewellyn", "Ayşe Demir", "Mrs. Whitcombe", "Bruno Keller"], tail="""
Bruno Keller: The lift is working again. Whoever wrote the poem on the out-of-order sign, please come forward
> It rhymed "stairs" with "despairs", it was very good
Mrs. Whitcombe: It was me
(2h) Gareth Llewellyn: Bins go out on Tuesday this week because of the holiday
Ayşe Demir: Thank you, I would have forgotten
Mrs. Whitcombe: I made too many mince pies. They're on the second-floor windowsill until they're gone
"""),
    Chat(10, "Zoë Lindqvist", "2026-12-28 14:38", "friend", 3900, """
> What did you decide about the shoes?
< Boots for the hills, silly shoes for midnight
> Correct
< Can I put half my things in your suitcase on the way back? I'm going to buy tiles again
> You said never again after the last tiles
< I said never again *that many* tiles
> Fine. Six tiles, and you carry them on the stairs
< Eight
"""),
    Chat(11, "Tuesday climbers", "2026-12-28 13:05", "climb", 4700, since="2023-01-17",
         members=["Oluwaseun Adeyemi", "Théo Lambert", "Stefan Popović", "Hana Kim"], tail="""
Théo Lambert: Wall is open tomorrow but closes at six
Oluwaseun Adeyemi: I'll be there from three. I have to climb off about eleven potatoes
Hana Kim: Same, but with dumplings
> I'm packing tomorrow, so go without me. Someone please finish the green one in the corner
Stefan Popović: That route has personally insulted me
> Back on the 5th, save me some skin
"""),
    Chat(12, "Łukasz Nowak", "2026-12-28 12:40", "friend", 3300, """
< Serious question. Is one suit jacket enough for New Year's Eve?
> It's Marina's kitchen, not the opera
< Last year Tomás wore a bow tie
> Last year Tomás wore a bow tie to the beach
< So yes to the jacket
> Yes to the jacket. Will the cheese get through security?
< It's a hard cheese. I read the rules twice
"""),
    Chat(13, "Nora", "2026-12-28 11:16", "family friend", 3700, """
< Mum asked me if you're "seeing someone in Lisbon" again
> I'm seeing nine people and a soup
< That's what I told her. She didn't laugh
> Did you find the charger I left?
< In the trifle fridge. Don't ask
> Post it? Or keep it, I'll be over on the 9th
< Keeping it. Consider it rent for the trifle
"""),
    Chat(14, "Chloé Dubois", "2026-12-28 10:02", "friend friend fr", 2100, """
< Tu préfères le vin rouge ou le blanc pour jeudi ?
> Both, on est neuf
< Good answer. I'm bringing two bottles from my father's cellar, he doesn't know yet
> Your poor father
< He knows. He left them by the door with a note that says "je ne sais rien"
> I need to meet this man
"""),
    Chat(15, "Søren Dahl", "2026-12-27 22:19", "friend", 1900, """
< I packed the speaker, the thermos and a head torch
> Why the head torch?
< You were there last year. You know why
> The cellar. Right. Bring two
< Already did
"""),
    Chat(16, "Mum", "2026-12-27 19:30", "family", 4200, since="2022-08-20", tail="""
< The Hendersons say hello. Their Peter is a dentist now
> That's nice for Peter
< I'm only mentioning it
> Is Dad's knee any better?
< He says so, then he goes down the stairs backwards. We're seeing someone on the 6th
> Good. Tell me what they say, please
< I will. Did you eat?
> Leftover stuffing, on toast
< Good x
"""),
    Chat(17, "Product & Design", "2026-12-23 17:41", "work", 4600, since="2024-01-08",
         members=["Priya Raman", "Kiran Mehta", "Renée van Dijk", "Naledi Dlamini"], tail="""
Renée van Dijk: Last thing before the break: the onboarding draft is signed off
Kiran Mehta: By everyone? Even legal?
Renée van Dijk: Even legal. They used an exclamation mark
> Framing that email
Naledi Dlamini: Support is covered until the 4th, the rota is in the shared folder
Priya Raman: Then I'm closing the laptop. Have a lovely break, all of you
> You too. Nobody open anything until January
"""),
    Chat(18, "Amara Okafor", "2026-12-27 17:55", "friend", 2300, unread=1, tail="""
> How was the wedding?
< Four hundred guests and I danced with roughly all of them
> And the shoes?
< The shoes left early. I stayed until five
> I want the full story and at least one video
< Phone call on Wednesday, get comfortable
"""),
    Chat(19, "João Pedro Azevedo", "2026-12-27 15:12", "pt pt friend", 1700, """
< Então, sempre vens passar o ano a Lisboa?
> Vou! Chego na quinta à tarde
< Boa! Dia 2 há concerto na Mouraria, se quiseres aparecer
> Quero muito, mas nesse dia vamos a Sintra. Voltamos a tempo?
< Começa às dez da noite, dá perfeitamente
> Então conta comigo e com mais três
"""),
    Chat(20, "Slow Readers Club", "2026-12-26 20:40", "book", 2700, since="2023-09-05",
         members=["Siobhán Byrne", "Adaeze Nwosu", "Gareth Llewellyn", "Eilidh MacLeod"], tail="""
Siobhán Byrne: We're meeting on the 14th of January and I expect everyone to have reached at least chapter three
Adaeze Nwosu: Chapter three of which book
Siobhán Byrne: Adaeze
Gareth Llewellyn: I finished it. I didn't care for the ferryman
Eilidh MacLeod: The ferryman is the whole point, Gareth
> I'm taking it on the plane. I'll have opinions by Thursday
"""),
    Chat(21, "Beatriz Nogueira", "2026-12-26 13:27", "pt friend", 1400, """
< Feliz Natal atrasado! Comeste muito?
> Feliz Natal! Demais, como sempre. E vocês?
< A minha avó fez rabanadas para um batalhão
> Guarda-me uma, chego quinta
< Não garanto nada, o meu irmão está cá em casa
"""),
    Chat(22, "Siobhán Byrne", "2026-12-26 11:08", "friend book", 2000, """
< The dog has eaten one of the wise men
> Which one?
< The one with the frankincense. We've put a pepper mill in his place
> Honestly, it probably smells the same
< Nobody has noticed yet. I'm giving it until Epiphany
"""),
    Chat(23, "Mateusz Zieliński", "2026-12-25 18:33", "friend", 1200, """
< Merry Christmas from the mountains! There's more snow than road
> Merry Christmas! Are you stuck or just enjoying it?
< Both. We have bread, cards and one very smug cat
> Sounds like a perfect week. Drive carefully on the way back
<DELETED Sorry, wrong chat, that was for my brother
"""),
    Chat(24, "Nguyễn Thị Lan", "2026-12-25 10:20", "friend work", 1300, """
< Merry Christmas! The kids say thank you for the train set
> Did they build it already?
< It goes under the sofa and comes out with dust and a sock
> That's exactly what a railway should do
< Come and see it in January. Bring socks
"""),
    Chat(25, "Fernanda · Graça flat", "2026-12-27 12:44", "repair", 0, count=14, since="2026-12-01", tail="""
< Good afternoon! The flat is ready from Wednesday at 15:00. How many people will stay?
> Good afternoon! Four people until Sunday. One of them arrives very late on Wednesday, around midnight
< No problem, I will leave the key in the box next to the blue door. Please close the shutters if it rains
> Of course. Is there a supermarket nearby?
< Yes, down the hill on the left, until 21:00. On the 1st everything is closed, so buy bread on Thursday
> Very good tip, thank you
"""),
    Chat(26, "Thursday five-a-side", "2026-12-24 12:15", "football", 2600, since="2023-03-09",
         members=["Oscar Lindgren", "Hassan El-Amrani", "Kofi Mensah", "Ravi Subramaniam"], tail="""
Oscar Lindgren: No game on the 31st, obviously
Kofi Mensah: Speak for yourself, I'm in peak condition
Hassan El-Amrani: You pulled something tying your laces last week
Kofi Mensah: It was a complicated knot
> Back on the 7th. Whoever has the bibs, please wash the bibs
Ravi Subramaniam: Define wash
"""),
    Chat(27, "Ólafur Jónsson", "2026-12-24 09:50", "friend", 900, """
< Gleðileg jól! We have two hours of daylight and I'm spending both of them in a hot pool
> Merry Christmas! I'm jealous of everything except the daylight
< Come in June, then you can be tired and never sleep
> Deal. Put me down for the midsummer weekend
"""),
    Chat(28, "Dad", "2026-12-23 20:02", "family", 1500, """
< Which side does the oil go in
> Left, under the yellow cap
< Found it. Car is happier
> And you?
< Also happier. See you tomorrow, mind the ice
"""),
    Chat(29, "Giulia Moretti", "2026-12-23 14:36", "it friend friend friend", 1000, """
< Allora, il panettone è arrivato intero?
> Intero sì, ma è durato venti minuti
< Bravi. L'anno prossimo ne spedisco due
> Then I'm sending you a proper Christmas pudding, it's only fair
< Is that the one you set on fire?
> That's the one
< Va bene, ma lo accendo sul balcone
"""),
    Chat(30, "Launch week", "2026-12-18 18:25", "work", 1900, since="2026-06-01",
         members=["Kiran Mehta", "Ravi Subramaniam", "Emma Johansson", "Naledi Dlamini"], tail="""
Kiran Mehta: It's live. All green for an hour now
Naledi Dlamini: Two support tickets, and one of them is a compliment
Emma Johansson: Can we print the compliment?
> Print it, frame it, hang it next to the coffee machine
Ravi Subramaniam: Great work, everyone. Go home
"""),
    Chat(31, "Hassan El-Amrani", "2026-12-22 21:10", "friend football", 1600, """
< Did you ever try the lemon thing with the chicken?
> Twice this week. My kitchen smells like your mother's house
< She'll be unbearable when I tell her
> Tell her I still can't get the olives right
< Nobody can. She lies about the olives
"""),
    Chat(32, "Pedal & Pine Bikes", "2026-12-21 16:04", "bike", 0, count=48, since="2024-04-15", tail="""
< Hi, your bike is ready. New chain, new brake pads, and we straightened the back wheel
> Wonderful, thank you! Can it stay with you until the 5th?
< Sure, it's warm and dry here. Total is 74 when you pick it up
> See you on the 5th
"""),
    Chat(33, "Renée van Dijk", "2026-12-21 11:32", "work friend", 1500, """
< I'm moving our January planning to the 12th, so nobody starts the year with a spreadsheet
> You are a kind and wise person
< I'm a person who is on a ferry until the 10th
> Even wiser. Enjoy the sea
"""),
    Chat(34, "José Ángel Ruiz", "2026-12-20 22:41", "es friend friend friend", 900, """
< ¿Al final vienes a Sevilla en primavera?
> Sí, pero después de la feria, que si no no duermo
< Nadie viene a Sevilla a dormir
> Lo sé, por eso vengo tres días y no una semana
< Te preparo la habitación del patio
"""),
    Chat(35, "Anna-Lena Krüger", "2026-12-20 15:18", "de friend friend friend", 800, """
< Hast du den Kalender bekommen? Der mit den hässlichen Vögeln
> Ja! February is a pigeon wearing a tiny hat
< Februar ist mein Lieblingsvogel
> He's on the kitchen wall already. Danke dir, wirklich
< Sehr gerne. Guten Rutsch!
"""),
    Chat(36, "Canal Street Choir", "2026-12-19 21:55", "choir", 2100, since="2023-10-10",
         members=["Eilidh MacLeod", "Zsófia Horváth", "Mr. Abernathy", "Adaeze Nwosu"], tail="""
Mr. Abernathy: A splendid concert. The altos were heroic
Eilidh MacLeod: The altos were terrified
Zsófia Horváth: Somebody in the front row cried during the lullaby
> That was my neighbour Mrs. Whitcombe. She'd like us to do it again
Mr. Abernathy: Rehearsals resume on the 11th. Bring pencils
"""),
    Chat(37, "Oluwaseun Adeyemi", "2026-12-19 13:09", "climb friend", 1100, """
< I dreamt about the overhang
> Did you get it?
< In the dream I used my teeth
> Is that allowed?
< Nobody stopped me
"""),
    Chat(38, "Willow Vets", "2026-12-18 10:44", "vet", 0, count=36, since="2025-03-20", tail="""
< Good morning. Miso's results are back and everything looks healthy
> That's such a relief, thank you
< Same food as before, just a little less of it. Next check-up in June
> Miso won't like that, but understood
"""),
    Chat(39, "Олена Коваль", "2026-12-17 19:26", "uk friend friend", 0, count=170, tail="""
< Привіт! Дякую за листівку, вона вже на холодильнику
> I'm so glad it arrived! How is the new flat?
< Маленька, але сонячна. Є місце для гостей
> Then I'm coming in spring, with cake
< Чекаю на тебе і на торт
"""),
    Chat(40, "佐藤 健", "2026-12-17 08:15", "ja friend friend", 0, count=150, tail="""
< お土産ありがとう。もう全部食べちゃった
> All of it? The box said it serves eight
< 一人で八人分、頑張りました
> I'm proud and slightly worried
< 来年は東京で会おうね
"""),
    Chat(41, "Kiran Mehta", "2026-12-16 16:58", "work", 1400, """
< Quick one: is the date format in the export day first or month first?
> Day first everywhere except the one place it isn't
< The invoice?
> The invoice
< I'll fix the invoice
"""),
    Chat(42, "Flat hunting", "2026-12-14 20:33", "home friend", 900, since="2026-03-14",
         members=["Amara Okafor", "Nora"], tail="""
Amara Okafor: We got it!! The one above the bakery
Nora: THE BREAD FLAT
> I'm so happy for you. When do you get the keys?
Amara Okafor: First of February. I need people who can carry a sofa up four floors
Nora: Suddenly I live abroad
"""),
    Chat(43, "Eilidh MacLeod", "2026-12-13 12:20", "friend choir book", 1100, """
< I've knitted you something and you have to wear it in front of me at least once
> What colour is it?
< That's not the right question
> How many sleeves does it have?
< Now you're getting there
"""),
    Chat(44, "İpek Yıldız", "2026-12-12 18:47", "friend", 800, """
< Your postcard from Ghent took five weeks and arrived in perfect condition
> Where did it go?
< There's a stamp from Oslo on it
> It's had a better autumn than I did
< Görüşürüz! Next one to İzmir, please, I'm moving
"""),
    Chat(45, "Cousins", "2026-12-11 21:14", "family friend", 1300, since="2022-12-01",
         members=["Nora", "Dylan", "Maeve", "Rory"], tail="""
Dylan: Who has Grandad's record player?
Maeve: Me, and I'm not giving it back
Rory: She plays the same two records
Maeve: They're the two good ones
> Put on the brass band one for me
"""),
    Chat(46, "Théo Lambert", "2026-12-10 19:39", "climb fr", 700, """
< Tu as toujours mon descendeur ?
> Yes, it's in my blue bag. I'll bring it on Tuesday
< Merci ! Et mes chaussettes ?
> The socks are gone, Théo. Let them go
"""),
    Chat(47, "Naledi Dlamini", "2026-12-08 15:51", "work friend", 900, """
< The customer from Ghent wrote back. The fix worked
> Finally! Was it the accent in the street name?
< It was the accent in the street name
> It's always the accent
"""),
    Chat(48, "Portuguese class", "2026-12-07 20:16", "pt study", 1200, since="2025-01-13",
         members=["Professora Lurdes", "Bruno Keller", "Eilidh MacLeod"], tail="""
Professora Lurdes: Boa noite! Para janeiro, escrevam dez frases no pretérito perfeito
Bruno Keller: Can they be ten sad sentences?
Professora Lurdes: Se estiverem corretas, podem ser tristes
> Eu comi o trabalho de casa
Professora Lurdes: Muito bem. Faltam nove
"""),
    Chat(49, "Oscar Lindgren", "2026-12-05 22:07", "football friend", 800, """
< I've watched the replay. It crossed the line
> There is no replay, Oscar
< In my heart there is
> Fine. Four-four, and we never speak of it again
"""),
    Chat(50, "Aunt Rosa", "2026-12-04 17:22", "family", 700, """
< Thank you for the flowers, darling. They're on the piano where everyone can see them
> You deserve a bigger piano
< I deserve a bigger house, but the piano will do
> How's the hip?
< Dancing by Easter, the doctor says. I said February
"""),
    Chat(51, "Zoë's birthday (shh)", "2026-11-21 23:12", "friend food", 400, since="2026-09-28",
         members=["Marina Costa", "Łukasz Nowak", "Søren Dahl"], tail="""
Marina Costa: She cried at the cake, so I'm calling it a success
Łukasz Nowak: I cried at the price of the cake
Søren Dahl: Worth it. Nobody say anything about next year's plan in the other group
> My lips are sealed. Has anyone got the photo with the candles?
Marina Costa: Sending it tomorrow, I look incredible
"""),
    Chat(52, "Mehmet the plumber", "2026-11-30 09:18", "repair", 0, count=70, since="2023-11-20", tail="""
< Good morning, I'm outside
> Coming down now!
(2h) < Finished. The old washer was from 1987, I left it on the sink for you
> It's going in a museum. Thank you, Mehmet
"""),
    Chat(53, "Adaeze Nwosu", "2026-11-28 20:49", "study friend book", 1100, """
< I passed!!! All of it!
> I KNEW IT. How are you celebrating?
< Sleeping for a week, then dancing for a week
> I'm free for the second part
"""),
    Chat(54, "Sourdough support group", "2026-11-24 19:03", "food friend", 1500, since="2023-02-20",
         members=["Siobhán Byrne", "İpek Yıldız", "Gareth Llewellyn"], tail="""
Gareth Llewellyn: Mine has a crust like a roof tile
İpek Yıldız: More water, less oven, and an apology
Siobhán Byrne: I dropped mine and it dented the floor
> Did the bread survive?
Siobhán Byrne: Not a mark on it
"""),
    Chat(55, "Gareth Llewellyn", "2026-11-19 08:52", "neighbours friend", 700, """
< Could you feed the fish while we're in Swansea? Friday to Monday
> Of course. Same amount as last time?
< Half. They've been told off by the vet
> Understood. I'll be firm but kind
"""),
    Chat(56, "Zsófia Horváth", "2026-11-15 16:29", "friend choir", 700, """
< I found my grandmother's poppy seed roll recipe, but all the quantities are "enough"
> How much is enough?
< She'd say you'll know
> I won't know
< Come over on Saturday, we'll not know together
"""),
    Chat(57, "Ravi Subramaniam", "2026-11-11 14:05", "work football", 900, """
< Thanks for covering the demo. How was it?
> The projector turned everything pink and they loved it
< Should we make it pink?
> That was their first question too
"""),
    Chat(58, "ليلى حداد", "2026-11-08 18:36", "ar friend friend", 0, count=140, tail="""
< مرحبا! وصلنا إلى البيت، شكرا على كل شيء
> So glad you're home safe! The kids were an absolute joy
< يسألون متى نزورك مرة أخرى
> Any time. The blue blanket is staying on their bed
< إن شاء الله في الربيع
"""),
    Chat(59, "Film night", "2026-10-30 22:58", "film friend", 1400, since="2023-10-20",
         members=["Hassan El-Amrani", "Hana Kim", "Zsófia Horváth"], tail="""
Hana Kim: Whoever chose that has to explain the ending
Hassan El-Amrani: The boat was a metaphor
Zsófia Horváth: The boat was a boat
> I was asleep from the boat onwards
Hana Kim: Next month I'm choosing and there will be jokes in it
"""),
    Chat(60, "Kofi Mensah", "2026-10-18 13:44", "friend football", 900, """
< My son told his teacher that you're a pilot
> I told him I sat next to a pilot once
< Well, you're doing careers day in November
> I'd better buy a hat
"""),
    Chat(61, "Garden plot 27", "2026-10-11 11:37", "neighbours food", 1000, since="2024-03-03",
         members=["Mrs. Whitcombe", "Ayşe Demir"], tail="""
Mrs. Whitcombe: The last of the squash are in. One of them looks like the mayor
Ayşe Demir: It really does
> I'm not cooking the mayor
Mrs. Whitcombe: Then I'll put the bed to sleep for winter. Garlic goes in next week
"""),
    Chat(62, "Emma Johansson", "2026-12-18 09:27", "work", 800, """
< Are you bringing the good markers to the workshop?
> I'm bringing the good markers and hiding them from Kiran
< He took the purple one home last time
> We don't talk about the purple one
"""),
    Chat(63, "Stefan Popović", "2026-09-26 19:50", "climb friend", 600, """
< Sunday, big rock, small sandwiches?
> Yes. What time do we leave?
< Seven, before the wind gets ideas
> I'll bring the rope and medium sandwiches
"""),
    Chat(64, "Old housemates", "2026-08-15 21:33", "friend home", 1600, since="2022-08-15",
         members=["Mateusz Zieliński", "Amara Okafor", "Dylan"], tail="""
Dylan: Walked past the old house today. They painted the door
Amara Okafor: What colour?
Dylan: Beige
Mateusz Zieliński: I need to sit down
> We should have taken the door with us
"""),
]

MARKERS = [
    (1, "2023-03-18 10:05", """
< I found the place. It's called Café Aurora, it has four tables and a parrot
> A parrot?
< The parrot runs Café Aurora. The owner just works there
"""),
    (1, "2023-09-02 09:40", """
> Is Café Aurora open on Sundays?
< Until two. Go early, the almond cake disappears
"""),
    (1, "2024-05-11 16:12", """
< I'm at café aurora and the parrot just asked for the bill
> Tell the parrot I say hello
"""),
    (1, "2025-02-22 11:30", """
> Walked past a sign that said Cafe Aurora and got excited, but it was a hairdresser
< Café Aurora would never cut your hair. The parrot has opinions though
"""),
    (1, "2025-10-04 09:15", """
< Meet you at Cafe\u0301 Aurora in twenty minutes?
> Make it thirty, I'm still looking for shoes
"""),
    (2, "2023-05-20 09:02", """
Marina Costa: Breakfast plan: Café Aurora, ten o'clock, bring cash
Łukasz Nowak: Is Café Aurora the one with the parrot?
Marina Costa: It is THE one with the parrot
Priya Raman: I'm at Cafe Aurora already, I got us the window
"""),
    (2, "2023-05-21 10:20", """
Zoë Lindqvist: Did anyone leave a green hat at Café Aurora? The parrot is guarding it
Søren Dahl: That's mine, tell the parrot I'm coming
"""),
    (2, "2024-01-13 18:44", """
Tomás Ferreira: Bad news, café aurora is closed for repairs until March
Chloé Dubois: Café Aurora fermé ? Je suis en deuil
> Who is looking after the parrot?
Tomás Ferreira: The baker next door
"""),
    (2, "2024-03-09 08:51", """
Marina Costa: CAFÉ AURORA IS OPEN AGAIN
Priya Raman: Booking flights
Łukasz Nowak: Same parrot?
Marina Costa: Same parrot, new chairs
"""),
    (2, "2024-10-05 10:33", """
Søren Dahl: The coffee at Café Aurora has gone up to 1.40, civilisation is over
Tomás Ferreira: It was 0.80 when I was a student and Café Aurora still had the old counter
"""),
    (2, "2025-05-17 09:12", """
Zoë Lindqvist: Whoever is awake: café aurora, now, the light is ridiculous
Chloé Dubois: Ten minutes
Priya Raman: Order me what the parrot is having
"""),
    (2, "2025-05-18 11:47", """
Łukasz Nowak: I left my heart and my phone charger at Café Aurora
Marina Costa: The charger is behind the counter at Café Aurora. The heart, I can't help you
"""),
    (2, "2026-01-17 12:08", """
Priya Raman: I tried to recreate the Café Aurora almond cake at home
> And?
Priya Raman: It's a brick, but an almond brick
"""),
    (2, "2026-04-25 10:01", """
Tomás Ferreira: Table for seven at café aurora, they've put us next to the parrot
Søren Dahl: An honour
Chloé Dubois: Is there still a queue at Café Aurora on Saturdays?
Tomás Ferreira: Not if you know the parrot
"""),
    (6, "2023-08-12 15:20", """
< My cousin wants to buy Café Aurora
> With or without the parrot?
< Nobody can buy the parrot
"""),
    (6, "2024-07-06 10:55", """
< Vou ao Café Aurora, queres alguma coisa?
> Um bolo de amêndoa, se faz favor
"""),
    (8, "2024-02-10 13:18", """
< If we worked from Café Aurora for a week, would anyone notice?
> The parrot would be on every call
"""),
    (8, "2025-06-14 17:36", """
> Do you still have that photo of us outside Café Aurora?
< The blurry one? It's my lock screen
"""),
    (10, "2024-06-08 11:22", """
< I drew the parrot from cafe aurora, look
> It has the exact same judgement in its eyes
< I'm sending a print to Café Aurora for the wall
"""),
    (10, "2026-02-07 09:58", """
< They hung it up! My drawing is on the wall at Café Aurora
> Famous at last
"""),
    (12, "2025-03-15 14:04", """
< What was the street name for Café Aurora? I'm sending my sister there
> Up the steps behind the church, blue shutters, then listen for the parrot
"""),
    (14, "2024-09-14 16:41", """
< Le Café Aurora me manque
> Moi aussi. Spring?
"""),
    (15, "2023-11-04 12:15", """
< I'm teaching my niece to say "Café Aurora" so the parrot will like her
> Has the parrot met a child before?
"""),
    (19, "2024-04-20 10:10", """
< Amanhã às nove no Café Aurora?
> Lá estarei
"""),
    (19, "2025-07-19 18:02", """
< Vão gravar uma cena de um filme no Café Aurora
> O papagaio vai ser uma estrela
"""),
    (21, "2025-01-25 11:11", """
< O Café Aurora mudou o pão, agora é da padaria da minha tia
> A tua tia vai ficar milionária
"""),
    (4, "2025-04-12 15:27", """
< Do you know a good café in Lisbon? We land in May
> Café Aurora. Go hungry and be polite to the parrot
"""),
    (16, "2024-08-10 12:33", """
> Sending you a postcard from Café Aurora today
< Is that the one with the bird? Your father still does the voice
"""),
    (3, "2025-03-04 10:12", """
> I had a good morning at Café Aurora, just reading. No phone
< Hold on to how that felt
"""),
    (23, "2024-11-16 19:20", """
<DELETED Ignore that, I meant Café Aurora on the other street
"""),
    (12, "2024-08-24 13:05", """
< The seamstress who fixed my jacket has a shop called Silkneedle, two doors down from the pharmacy
> She did a beautiful job. You can't even see where it tore
"""),
    (3, "2024-04-16 09:32", """
< The code word for the front door is quietlock. Please don't share it
> Quietlock, understood
"""),
    (3, "2025-01-21 16:48", """
> Is it still quietlock for the evening sessions?
< Yes, quietlock until the summer
"""),
    (3, "2026-02-17 08:57", """
< We have changed the entrance. The old quietlock word no longer works, please ring the bell
"""),
    (2, "2024-06-22 23:41", """
Łukasz Nowak <DELETED The surprise for Zoë is written in vanishedink on the back of the map
Łukasz Nowak: Please nobody read what I just deleted
"""),
    (13, "2025-08-09 20:14", """
<DELETED Mum's present is the vanishedink pen set, don't tell her
< Forget you saw that
> Saw what?
"""),
    (10, "2025-12-06 17:03", """
<DELETED I wrote my locker code in vanishedink and now I can't find it
< Never mind, found it
"""),
]
