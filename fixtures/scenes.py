"""Authored conversation scenes that fill the older history.

Every person, place and business is invented. Notation:
  @tags start-end    tags a chat can draw on, then the local hours the scene can start in
  A B C              speakers cast at random from the chat, the archive owner included
  M / T U            the archive owner / other people only
  [x|y]              pick one, nesting allowed, an empty choice is fine
  {slot}             one value from POOLS, fixed for the scene; {slot2} is a different value
The yearly tag limits a scene to about once a year per chat. Scenes with C only run in groups.
CLOSERS are short replies added after some scenes; they repeat across the archive, as they do in life.
"""

POOLS = {
    "day": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "weekend": ["Saturday", "Sunday", "Saturday morning", "Sunday afternoon", "Saturday evening", "Sunday morning"],
    "time": ["7", "8", "half six", "half seven", "19:30", "8ish", "quarter past seven", "6:45", "20:15", "around 9"],
    "slot": ["9:15", "10:00", "10:30", "11:45", "14:00", "14:30", "15:15", "16:00", "13:20", "9:40", "16:45"],
    "mins": ["5", "10", "12", "15", "20", "25", "40", "8"],
    "name": ["Ines", "Marcus", "Freya", "Tobias", "Leila", "Callum", "Noor", "Petra", "Dmitri", "Lotte", "Elodie",
             "Rasmus", "Imogen", "Farid", "Paloma", "Anders", "Mirela", "Conor", "Saskia", "Bilal", "Wren", "Ximena",
             "Jonas", "Aoife", "Kwame", "Maëlle", "Tadeusz", "Linnéa", "Raúl", "Yasmin"],
    "place": ["the corner table at Pilar's", "that noodle bar by the bridge", "the Lantern", "Osteria Nove", "the Blue Door",
              "Kebab Palace on Mill Road", "the pizza place with the bad mural", "Juniper", "the Persian place near the cinema",
              "Little Saigon", "Fig & Fennel", "the pub with the dog", "Taberna do Largo", "Hotpot House", "the Copper Pot"],
    "cafe": ["the bakery on Canal Street", "Moth Coffee", "the kiosk in the park", "Bramble", "the station café",
             "Paper Crane", "that tiny roastery", "the bookshop café", "Oat & Ember", "the museum café"],
    "dish": ["mushroom risotto", "lentil soup", "dal", "shakshuka", "fish pie", "aubergine parmigiana", "lamb tagine",
             "pumpkin gnocchi", "bacalhau", "ramen", "roast chicken", "potato salad", "chickpea stew", "pierogi",
             "jollof rice", "pho", "leek tart", "feijoada", "spinach lasagne", "okonomiyaki"],
    "bake": ["banana bread", "lemon drizzle", "cinnamon buns", "rye loaf", "carrot cake", "plum crumble",
             "cardamom knots", "almond cake", "focaccia", "ginger biscuits", "pastéis de nata", "apple strudel"],
    "thing": ["big umbrella", "phone charger", "grey scarf", "blue jumper", "rucksack", "water bottle", "sunglasses", "notebook",
              "bike lock", "cake tin", "reading glasses", "house key", "corkscrew", "headphones", "raincoat", "green hat"],
    "city": ["Porto", "Ghent", "Kraków", "Trieste", "Gothenburg", "Seville", "Edinburgh", "Ljubljana", "Marseille", "Leipzig",
             "Reykjavík", "Bologna", "Valencia", "Tallinn", "Malmö", "Lyon", "Galway", "Zürich", "Braga", "Utrecht"],
    "film": ["the submarine one", "that slow Danish thing", "the heist film", "the documentary about eels", "the new space one",
             "an old black-and-white comedy", "the one with the lighthouse", "the animated one about the fox",
             "that courtroom drama", "the musical everyone hates"],
    "book": ["The Salt Ledger", "Nine Winters", "A House of Small Rooms", "The Cartographer's Aunt", "Low Water",
             "Every Other Tuesday", "The Glass Orchard", "Letters to a Ferryman", "What the Heron Saw", "North of Everything"],
    "band": ["the brass band", "that Icelandic trio", "the fado night", "the cover band with the accordion", "the jazz quartet",
             "the synth duo", "the string group", "the Afrobeat lot", "the folk singer from the ferry"],
    "job": ["the boiler", "the kitchen tap", "the bathroom light", "the back gate", "the washing machine", "the dodgy socket",
            "the front door lock", "the shower drain", "the extractor fan", "the bedroom radiator"],
    "doc": ["pricing page", "onboarding draft", "budget sheet", "research summary", "roadmap", "release checklist",
            "interview summary", "contract draft", "hiring plan", "quarterly review", "support guide", "accessibility audit"],
    "bug": ["the export button", "the date picker", "the login redirect", "the search filter", "the invoice total",
            "the image upload", "the settings page", "the password reset email", "the mobile menu", "the sort order"],
    "client": ["Northwind Bakery", "the museum", "Alder & Finch", "the ferry company", "Brightwater", "the hospital trust",
               "Copperleaf", "the theatre", "Halden Foods", "the library network"],
    "pet": ["Biscuit", "Miso", "Pickle", "Otto", "Fado", "Juno", "Waffles", "Pierogi", "Nimbus", "Basil"],
    "weather": ["pouring", "freezing", "absolutely tipping it down", "gorgeous", "so windy", "foggy", "boiling", "grey but dry"],
    "plant": ["tomatoes", "courgettes", "beans", "sweet peas", "onions", "strawberries", "leeks", "squash", "radishes", "dahlias"],
    "route": ["the green one in the corner", "the overhang", "the slabby blue", "that purple traverse", "the yellow with the bad crimp",
              "the arête", "the black by the window", "the new red one"],
    "song": ["the Fauré", "the sea shanty", "the Welsh one", "the second carol", "the gospel piece", "the one in seven-eight",
             "the Portuguese lullaby", "the round"],
    "price": ["12", "18", "24", "30", "35", "9.50", "42", "16", "27", "55"],
    "num": ["two", "three", "four", "five", "six", "seven", "eight"],
    "gift": ["a record", "a nice pan", "concert tickets", "a plant", "that lamp", "a cookbook", "wool socks", "a map print",
             "a pottery voucher", "good olive oil"],
    "weekday": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    "spot": ["the water", "the fountain", "the pier", "that crooked church", "the lemon tree", "the ferry steps", "the yellow wall",
             "the bandstand", "the old crane", "the lighthouse", "the tram stop", "the fish stall", "the bridge", "the bonfire"],
    "gossip": ["is learning to drive a tram", "got locked out in slippers", "has adopted a second cat", "is moving to {city}",
               "quit to make candles", "has started swimming in the canal", "won a ham in a raffle", "is back with the drummer",
               "sold the car and bought a cargo bike", "has a podcast about bridges", "cut their own fringe", "is getting married in a barn",
               "grew a two-kilo tomato", "is on the local news for rescuing a duck", "has taken up the tuba", "failed the driving test again",
               "is writing a novel about eels", "painted the bathroom black", "ran into their old landlord on a volcano",
               "bought a boat without telling anyone", "is teaching the parrot next door Italian", "has given up coffee, pray for us",
               "got a tattoo of a radish", "is doing stand-up on {day}", "has moved into the flat above {cafe}"],
    "mishap": ["I set off the smoke alarm making toast", "I walked into a glass door", "I sent the wrong photo to my dentist",
               "I got on the train going the other way", "my umbrella turned inside out in front of a whole bus", "I locked myself on the balcony",
               "I waved back at someone who wasn't waving at me", "the bag split and there were onions all down the hill",
               "I wore two different shoes all day", "I fell asleep and woke up at the depot", "the zip went on my coat",
               "I called my boss Mum", "I put salt in the coffee", "a seagull took my entire lunch", "I spelled my own name wrong on a form",
               "the lift stopped between floors with a man and his harp", "I dropped my phone in the {dish}", "I left my {thing} in a taxi",
               "I cycled to the wrong office", "the cat walked across the keyboard and sent it"],
    "opinion": ["soup is better the next day", "nobody actually likes rooftop bars", "a sandwich needs a proper crust", "window seats are overrated",
                "the first slice belongs to the cook", "you can't trust a town without a bakery", "raisins ruin everything", "Sunday starts on Saturday night",
                "umbrellas are communal property", "a picnic needs a real plate", "the book was better, but only just", "cold pizza is a breakfast",
                "every kitchen needs a radio", "trains are better than planes, always", "a good queue is a sign of character", "olives are an acquired friend"],
    "memory": ["the night the tent blew away", "that lunch in {city} that lasted six hours", "the time we missed the last ferry",
               "the wedding with the goats", "the summer {pet} ate the map", "when {name} fell in the fountain", "the week it never stopped raining",
               "the walk with no path", "that awful karaoke place in {city}", "the picnic with the wasps", "the bus driver who sang",
               "the power cut on your birthday", "the campsite with one tap", "the snowball fight in {city}", "the hotel with the talking lift"],
    "chore": ["defrost the freezer", "sort the cables drawer", "renew my passport", "clean behind the fridge", "take the glass to recycling",
              "book the dentist", "fix the wobbly chair", "ring the bank", "wash the curtains", "answer that letter", "descale the kettle",
              "return the library books", "find the bottom of the laundry pile", "label the boxes in the hall", "bleed the radiators"],
    "prato": ["bacalhau à Brás", "arroz de pato", "caldo verde", "sardinhas", "açorda", "polvo à lagareiro", "feijoada",
              "peixinhos da horta", "arroz doce", "bifanas", "empadão", "sopa de peixe"],
    "quando": ["amanhã", "na sexta", "no sábado", "no domingo", "na quinta", "hoje à noite", "na próxima semana", "logo"],
    "onde": ["no miradouro", "na esplanada", "ao pé do rio", "na feira", "no mercado", "em casa da minha tia", "na paragem do elétrico",
             "no jardim", "à porta do cinema", "na padaria da esquina"],
    "pot": ["blue bowl", "teapot", "tall vase", "big mug", "serving plate", "little jug", "lopsided planter"],
    "part": ["chain", "back wheel", "front brake", "gears", "left pedal", "headset", "dynamo light"],
    "sight": ["a heron on the towpath", "a man walking a ferret", "two people carrying a piano", "a double rainbow",
              "a wedding in the launderette", "a fox asleep on a car", "a bus with nobody driving it", "someone rollerblading with a cello",
              "a cat in the pharmacy window", "a dog carrying its own lead"],
}

SCENES = """
@friend,close,trip 16-21
A: [Are you|You] free for [dinner|a quick bite|food] on {day}?
B: [Yes!|Yep,|I am,] [what time?|where are you thinking?|if it's not too late]
A: {place}, {time}? [I can book|I'll ring them|They don't take bookings so we should be early]
B: [Perfect|Done|Sold]. [I've been thinking about their {dish} all week|I'll come straight from work|Save me a seat if I'm late]

@friend,close,family 9-22
A: [Did I leave|Have you seen|Any chance I left] my {thing} at yours?
B: [Let me look|Hang on, checking|Hmm, one sec]
B: [Found it|Yes, it's here|Got it]. [It was under the coats|It was behind the sofa|It's on the kitchen table|{pet} was sleeping on it]
A: [Oh thank god|You're a hero|Phew]. [I'll grab it {day}|Can you bring it {day}?|I turned the whole flat upside down]
B: [No rush|It's not going anywhere|I'll put it by the door so we remember]

@friend,close,trip,family 8-21
A: [Running|I'm running] about {mins} minutes late, [sorry|so sorry]
B: [No worries|All good|Don't rush], [I only just left too|I've got a book|I'll get us a table|I'm late as well]
A: [The tram just sat there|Couldn't find my keys|Left my {thing} at home and had to go back|Missed the connection by seconds]
B: [Classic|Of course|It's always the way]

@friend,close,trip 10-21
A: [I just saw|You won't believe it, I just saw|Just walked past] {sight}
B: [No you didn't|I need a photo|What|Where??]
A: [By the station|Outside the market|Right outside my window|Near the bridge]. [Nobody else even looked up|I was too slow to get a picture|I'm still thinking about it]
B: [This is why I love it here|You always see the good stuff|I was there an hour ago and saw nothing]

@friend,close 18-23
A: [Watched|Finally watched|Just finished] {film}
B: [And?|Verdict?|Was it as long as people say?]
A: [Loved it|Good, but forty minutes too long|I cried twice and I'm not explaining why|I fell asleep, which I think was the intention]
B: [Adding it to the list|Okay, I'll give it a go {day}|I'll wait until it's streaming|{name} said exactly the same]

@friend,close,family 11-20
A: What was the [name of that|recipe for the] {dish} you made [last time|at {name}'s|for the birthday]?
B: [It's my aunt's|I made it up|It's from the green cookbook]. [Onions first, very slowly, then everything else|The trick is twice as much garlic as you think|You need to start the night before]
A: [How long in the oven?|Do I need the good stock?|Can I skip the wine?]
B: [About {mins} minutes, but keep looking at it|Until it smells right|You can, but it'll be sad]
A: [Okay, wish me luck|Reporting back later|If the alarm goes off you'll hear it from there]

@friend,close,family,trip 15-22
A: [Made|I made|Attempted] {bake} [today|this morning|instead of doing my taxes]
B: [Is there any left?|And you didn't bring me any?|Send some over immediately]
A: [Half of it|One slice, going fast|It collapsed in the middle but it tastes fine|There's a piece with your name on it]
B: [On my way|I'll swap you for some {dish}|You're wasted in your actual job]

@friend,close,trip 9-20
A: [Coffee {day}?|Do you have time for a coffee {day}?|Coffee this week?]
B: [Always|Yes please|Go on then]. {slot} at {cafe}?
A: [See you there|Perfect, my turn to pay|Works, I'll bring the {thing} you lent me]

@friend,close,trip 17-23
A: Did you get home [okay|alright]?
B: Yes, [just in|about ten minutes ago|finally]. [Shoes off, kettle on|The night bus was a whole adventure|I walked the last bit, it was lovely]
A: [Good. That was fun|Great to see you tonight|Good, sleep well]
B: [So fun|Let's not leave it so long next time|Same. Thank you for dinner]

@friend,close,trip 10-22
A: [Do you want to|Shall we] [see {band}|go to {band}] on {day}? [{name} has two spare tickets|Tickets are {price}|It's in that old chapel]
B: [Ooh, yes|I'd love to|Tempting]. [What time are doors?|How loud are we talking?|Can I tell you tomorrow?]
A: [Doors at {time}|Starts at {time}, but there's a support act|No rush, just let me know by {day2}]
B: [Count me in|Okay, yes, decided. I'm coming|Put me down for one]

@friend,close,trip 9-21
A: It's {weather} [here|out there]. [Still on for later?|Are we still walking?|Do we have a plan B?]
B: [I own a coat|There's no bad weather, only bad shoes|Plan B is soup]. [Let's see at lunchtime|I say we go anyway|We could do the museum instead]
A: [Fine, but you're buying the tea|Museum it is|Okay, brave face on]

@friend,close,trip 9-21
A: [Has anyone|Have you] been to {city}? [Thinking of going in spring|I found a silly cheap ticket|Work might send me there]
B: [Yes, years ago|Twice|No, but {name} lived there]. [Stay near the river, not the station|Go hungry|Bring proper shoes, it's all hills|Three days is plenty]
A: [Noted|Writing that down|You should come]. [Any food I shouldn't miss?|Is it walkable?|What's it like when it rains?]
B: [Just follow the queues|I had the best {dish} of my life there and never found the place again|Very, you won't need a bus]

@friend,close 20-24
A: [Are you awake?|You still up?|Random question]
B: [Unfortunately|Depends who's asking|Yes, why?]
A: [What was that song from {name}'s wedding?|Do you think {pet} remembers me?|Would you quit a job that's perfectly fine?|If you could only eat one soup forever, which one?]
B: [This is a daytime question|I need at least a minute|Go to sleep]
A: [So that's a no|I'm serious though|Okay, okay. Night]
B: [Night|We'll discuss it properly on {day}|Goodnight, you strange person]

@friend,close,trip 9-22
A: [How did it go|How was it] [today|with {name}|in the end]?
B: [Better than I expected|Honestly, a bit rough|Weirdly great|Long]. [I'll tell you properly on {day}|They laughed at the right bits|I talked too fast but I got through it|I need a sandwich and a lie down]
A: [Proud of you|I knew you'd be fine|Ugh, sorry. Do you want company or quiet?|Tell me everything]
B: [Thank you for asking|Quiet tonight, company tomorrow?|You're very kind]

@friend,close,family 9-21
A: {pet} [ate|has eaten|just knocked over] [half the {bake}|my {thing}|an entire plate of {dish}|the plant you gave me]
B: [Oh no|Of course|Haha poor {pet}]. [Any regrets?|Is everyone okay?|Honestly, fair]
A: [None whatsoever|Sleeping it off in the sun|Looking at me like it was my fault]
B: [Tell {pet} I said hello|Give that animal a cuddle from me|A true professional]

@friend,close,trip 10-21
A: How much do I owe you for [{day}|dinner|the tickets|the taxi]?
B: [I think it was {price}|{price} each|Call it {price}]. [No hurry|Or just get the next one|Whenever]
A: [Sent|Just transferred it|Done, thank you]. [Next one's on me|I rounded it up for the coffee]
B: [Got it, thanks|You didn't have to|Lovely, we're square]

@friend,close 11-21
A: [Need a second opinion|Quick poll|Help me choose]. [Green sofa or grey?|Do I cut my hair?|Is {price} too much for a lamp?|Do I text {name} back or leave it?]
B: [Green, obviously|Yes, but not on a {day}|Sleep on it|You already know the answer, you just want permission]
A: [I hate that you're right|That's what {name} said|Fine]
B: [Send a picture when it's done|I'm always right about this and nothing else]

@friend,close,trip 13-22
A: Is {name} coming on {day}?
B: [I think so|Said yes, which means maybe|Not sure, I'll ask]. [Might be bringing a friend|Depends on the babysitter|Only after {time}]
A: [Okay, I'll count {num} of us|No problem, there's plenty of {dish}|Can you check they still don't eat fish?]
B: [Will do|Still no fish|On it]

@friend,close,trip,climb 9-20
A: My [knee|back|shoulder|ankle] [is not happy|is being dramatic again|hates me after yesterday]
B: [Ice it|Have you seen anyone about it?|Same, we're falling apart]. [Do the boring stretches|{name} knows a good physio|Rest it this week, please]
A: [I'll book something|I know, I know|After {day}, I promise]
B: [I'm going to check|Good. Really|I'm writing that down as evidence]

@friend,close,family,yearly 9-20
A: Happy birthday!! [Hope it's a good one|Hope someone is making you breakfast|Another year wiser, allegedly]
B: Thank you! [Off for lunch with {name}|I have cake for breakfast and no regrets|I'm ignoring it until {time}]
A: [There's a parcel on its way, it'll be late, act surprised|I got you {gift}, but it won't fit in the post|Celebrating properly on {day}, yes?]
B: [You shouldn't have, but I'm glad you did|I'm already surprised|Yes, please, and bring your singing voice]

@friend,close,family 10-21
A: What do we get {name}? [Birthday's on {day}|I'm useless at this|I've got no ideas]
B: [How about {gift}?|{gift}? Or is that boring?|Something they'd never buy themselves]
A: [Oh, that's good|They already have one|Could work]. [Split it between us?|How much is that, roughly?|I can pick it up {day2}]
B: [Split {num} ways it's nothing|About {price}|I'll order it tonight]

@friend,close 18-22
A: [I've started|Halfway through|About fifty pages into] {book}
B: [Oh, I loved that one|Don't rush the middle|Is that the sad one?]
A: [It's so good I missed my stop|The aunt is my favourite person in anything|I keep having to go back a page]
B: [Wait until the ferry|You can lend it to me next|Tell me when you get to the letter, I need to talk about it]

@close 8-10
A: Bom dia! [Slept?|How's the head?|Did you sleep?]
B: [Like a stone|Not enough|Beautifully]. [And you?|You?|Coffee is happening now]
A: [{pet} woke me at six|I've already been to the market, I'm unbearable|Bem. On my second coffee]

@close 21-24
A: [Going to bed|I'm off to bed|Can't keep my eyes open]. [Talk tomorrow?|We'll finish this tomorrow|Don't stay up]
B: [Dorme bem|Night night|Sleep well]. [Good luck with the {slot} thing|I'll be up late with this {doc}|Message me when you're up]
A: [Beijinhos|Boa noite|You too]

@close,pt 10-21
A: Olha, [já decidiste|já sabes] [a que horas chegas|se vens na sexta|o que levas para o jantar]?
B: [Ainda não|Mais ou menos|Sim!]. [Digo-te amanhã sem falta|Estou à espera de uma resposta|Levo a sobremesa, está decidido]
A: [Tá bem|Combinado|Ok, sem stress]. [Avisa quando souberes|Eu trato do resto|Guardo-te um lugar]

@close 11-20
A: [I'm at the market|At the shop], [do we need anything?|what was the cheese called?|are lemons on the list?]
B: [Lemons, always|The soft one with the thistle on the label|Bread, and the good butter]. [And something sweet|Get two, you know what happens|Only if it's not silly money]
A: [They only have the big one|Got it|There's a queue but I'm committed]
B: [Obg!|You're the best|Big one is fine. Big one is ideal]

@close 9-21
A: [How do you say|What's the Portuguese for] ["I'll believe it when I see it"|"it's raining sideways"|"stop feeding the cat"|"I'm not lost, I'm exploring"]?
B: [You don't. You just raise one eyebrow|There's a longer way and a ruder way|Say it in English, but slowly and disappointed]
A: [Very helpful|I'm putting that on a tea towel|I tried it on the neighbour and it worked]

@trip 9-22
A: [Right, planning|Can we settle this|Okay team]: [flat with a terrace or flat with a lift?|beach day or museum day?|early train or late train?]
B: [Terrace|The first one|Whichever has better coffee nearby]
C: [I vote for whatever involves less walking|Agree with {name}, and I never say that|I'm easy, just tell me where to stand]
A: [That's settled then|I'll put it in the doc|Nobody complain later]
B: [We will absolutely complain later|I reserve the right|Noted and ignored]

@trip 9-21
A: Who's got the [booking|tickets|address|code for the door]?
B: [Me|I do|I think {name} does]. [Sending it now|It's in the pinned message|Give me {mins} minutes, I'm on a bike]
C: [Same question from me|I asked this yesterday|Screenshot it this time, everyone]
A: [Got it, thanks|Pinned, printed and tattooed|Legend]

@trip 8-20
A: Train options for {day}: {slot} or {slot2}. [The later one is {price} cheaper|The early one has seats together|Both get in before dinner]
B: [Later|Early, I'll be awake anyway|The cheaper one]
C: [I can't do mornings, as you know|Fine with either|Early means we get the good light]
A: [Booking the {slot2}|Going once, going twice|Okay, booked. No refunds, no moaning]
C: [Thank you for being the adult|I owe you {price}, remind me|You're a saint]

@trip 12-23
A: The light [on the river|from the miradouro|over the rooftops] [last night|just now|on {day}] was unreal
B: [I took about forty photos and they're all of {name}'s elbow|Put them in the album!|I miss it already]
C: [Best evening of the year|I've still got sand in my {thing}|Same time next year?]
A: [Same time next year|I'm already looking at flights|Uploading now, be patient]

@trip 10-22
A: [Everyone|Folks], please add what you spent [on {day}|last weekend] to the sheet
B: [Done|Added the taxi and the {dish}|I paid {price} for something and I have no memory of what]
C: [Does the ice cream count?|I'm owed money for the first time in my life|Adding mine tonight]
A: [Ice cream always counts|Thank you. {name}, that means you too|Closing it on {day2}]

@trip 11-22
A: Does [anyone|somebody] have a [plug adapter|first aid kit|decent knife|picnic blanket|spare towel]?
B: [I've got two|Yes, bringing it|{name} always does]
A: [Perfect|One is enough|You're a life saver]
C: [I'll bring cards|I'll bring the speaker, and I take requests|I'm bringing snacks and opinions]

@trip 9-21
A: [Is it just me, or was the {dish} on {day} the best part of the trip?|Does anyone else think that hill was twice as steep as last year?|Is it just me, or has that {dish} ruined all others?]
B: [Not just you|I dream about it|It's just you]
C: [My calves still remember|We should have gone twice|I'd fly back for that alone]
B: [Next time we start there|Okay but the tram driver was the real star|{name} fell asleep on the tram, never forget]

@trip 17-23
A: [Restaurant on {day}|Table for {day}]: [how many are we?|hands up if you're coming]
B: [Me|I'm in|Me, plus {name}]
C: [Yes from me|In!|I'll be {mins} minutes late but yes]
A: [Booked for {time}|They can do {time} or nothing, so {time}|{num} of us at {time}, please be human beings about it]

@family 9-21
A: [Has anyone rung Gran|Who's calling Gran] [today|this week]?
B: [I did, on {day}|Going round tomorrow|I'll do it after dinner]. [She's in good form|She wants to know who took the {thing}|She beat me at cards again]
A: [Lovely|Bless her|That sounds right]

@family 10-20
T: [Are you coming|Will you be home] [for lunch on {weekend}|{weekend}]? [I'm doing the {dish}|There'll be {bake}|{name} is visiting]
M: [Yes, about {slot}|Wouldn't miss it|I can come after {slot}]. [Shall I bring anything?|Do you need a hand?|Is there parking?]
T: [Just yourself|Some milk, if you pass a shop|Bring your washing, I know you will]
M: [You know me too well|Will do|See you then x]

@family 9-21
T: Did you eat [properly|something green|a real lunch] today?
M: [Yes, {dish}|Define properly|I had soup, soup is a meal]
T: [Good|That's not an answer|I'm posting you some {bake}]
M: [I'm a grown adult|Please do|Thank you x]

@family 10-21
T: [How do I|Remind me how to] [turn the subtitles off|send a photo from the computer|get the big letters back on my phone|stop the telly talking to me]?
M: [Hold the button on the side|Settings, then the first one|Which screen are you on?]
T: [It's gone blue|Now it's in Italian|It says I need a password. I don't have a password]
M: [I'll ring you in {mins}|Don't press anything else|That's normal. Press back]
T: [All working. Don't know what I did|Fixed it by switching it off|Okay, ringing you]

@family 9-20
T: [Found this in the attic:|Look what turned up:|Clearing out the hall cupboard and found] [your old school report|the holiday photos from the lake|Grandad's {thing}|a whole box of postcards]
M: [Don't throw it away!|Oh wow|I thought that was gone]
T: [Keeping it on the shelf for you|It says you talk too much|There's one of you with that haircut]
M: [Burn that one|Accurate|I want a copy]

@family 8-20
A: [Doctor's appointment|Hospital check|The eye test] is [{day} at {slot}|moved to {day}]
B: [Do you want a lift?|Shall I come with you?|Who's driving?]
A: [{name}'s taking me|A lift would be lovely|It's only routine, don't fuss]
B: [I'll fuss a little|Okay. Ring me after|I'll be outside at {slot}]

@family 15-22
A: The [garden|front bed|greenhouse] is [doing well|a jungle|finally behaving]. [Come and take some {plant}|We have {plant} coming out of our ears|The {plant} have given up]
B: [I'll take a bag|You said that last year too|Did you water them this time?]
A: [Bring a box|Cheeky|I talk to them. It helps]

@work 8-18
A: [Morning.|Hi,] [Could you|Can you|When you have a minute, could you] look over the {doc} [before {slot}|today|before it goes to {client}]?
B: [Sure|Yes|Will do]. [I've got {mins} minutes before the next call|Is it the version from {day}?|I'll leave comments in the margin]
A: [Latest one, yes|Mainly the second half|Comments are perfect, thanks]
B: [Done. Two small things, otherwise it reads well|Left a few notes, nothing scary|Looks good. I'd cut the last paragraph]

@work 8-18
A: {client} [moved the call|would like to move the call] to {slot} [on {day}|today]
B: [Works for me|I have a clash but I can move it|Fine, I'll tell {name}]
A: [Great, updating the invite|Thanks for being flexible|I'll send a new agenda]

@work 9-18
A: [Heads up,|Just so you know,] {bug} is [broken again|acting up on older phones|failing for {client}]
B: [Looking|On it|Can you send me the steps?]. [Did it start after {day}?|Is it everyone or just them?]
A: [Only when the name has an accent in it|Just them, as far as we know|Since this morning, I think]
B: [Found it. Embarrassing one|Fix is ready, needs a second pair of eyes|It's a one-line fix and a very long test]
A: [You're quick|Thank you, I'll let them know|I'll review it now]

@work 9-18
A: [How are we doing on|Where are we with] the {doc}?
B: [Nearly there|About eighty percent|Waiting on numbers from {name}]. [You'll have it by {day}|I want one more pass|The tricky bit is done]
A: [No panic|Brilliant|Shout if you need anything moved]

@work 12-14
A: [Lunch?|Anyone for lunch?|I'm going out for food, want anything?]
B: [Yes, desperately|Two minutes|Could you get me the {dish}?]. [Meet you downstairs|I'll pay you back|I've been staring at the {doc} since nine]
A: [By the door|They're out of that, getting you the soup|Okay, going now]

@work 9-17
A: [Really good job|That went well|Nice work] [with {client}|this morning|on the {doc}]
B: [Thanks!|Team effort|Oh, thank you]. [I was more nervous than I looked|{name} did the hard part|They asked good questions]
A: [It didn't show|I'll pass that on|Go and get a proper coffee]

@work 15-19
A: [I'm logging off|Heading out now|That's me for today]. [Anything urgent before I go?|The {doc} is in the shared folder|Back on {day}]
B: [All quiet|Nothing that can't wait|Go, enjoy your evening]
A: [See you tomorrow|Thanks, have a good one|Speak {day}]

@work 9-17
A: [Could we|Can we] [push|move] [our catch-up|the review|the planning session] to {day}? [Dentist|I've double-booked myself|The {doc} isn't ready and I'd rather be honest]
B: [Of course|No problem at all|Thank you, I needed that too]. [{slot}?|Same time?|I'll find a slot]
A: [Ideal|Perfect|{slot} it is]

@work 10-18
A: [What do you think about|Any thoughts on] [asking {name} to join|dropping the second meeting|showing {client} an early version]?
B: [I like it|Risky but I like it|Not yet, I think]. [Can we see how {day} goes first?|They'd rather see something rough than nothing|It would save us all an hour]
A: [Fair|Let me write it up|I'll raise it on {day2}]

@neighbours 8-21
A: [Is anyone else's|Has anyone else's] [heating off|hot water gone|internet down|bin not collected]?
B: [Yes, same here|Ours is fine on the second floor|Since about {slot}]
C: [I've rung them, they said by {day}|It came back when I switched it off and on|Happened last month too]
A: [Thanks for ringing|At least it's not just me|Okay, blankets it is]

@neighbours 9-20
A: There's a parcel for [{name}|number six|the top floor] [at mine|in the hallway|on the stairs]
B: [That's mine, thank you!|Will come and get it tonight|I'll take it up]
A: [No hurry, it's behind the door|It's surprisingly heavy|Ring twice, the bell sticks]

@neighbours 10-20
A: [Reminder:|Just a reminder,] [stairs cleaning|the residents' meeting|the bike room clear-out] is on {day} at {slot}
B: [Thanks, will be there|I can't make it, but I agree with whatever is decided|Can someone take notes?]
C: [Is there {bake}? Asking for turnout reasons|I'll bring chairs|Please move the pushchair from the landing first]
A: [There can be {bake}|Moved, sorry!|Thank you all]

@neighbours 17-22
A: [Sorry about|Apologies for] the [drilling|music|noise] [earlier|last night]. [Shelf is up now|It was {name}'s birthday|All finished]
B: [Didn't hear a thing|No problem, thanks for saying|Was that you? I quite liked it]
A: [You're very kind|There's {bake} on the step for whoever wants it|Won't happen again until next year]

@neighbours 9-19
A: Could someone [water my {plant}|feed {pet}|hold a spare key] [while I'm in {city}|until {day}]?
B: [Happy to|I can|Yes, I'm around]. [Just leave the key under the blue pot|Once a day?|Do they need talking to?]
A: [Every other day is fine|Thank you so much|I'll bring you something back]

@neighbours,friend 9-18
A: The {plant} are [ready|taking over|finally up]. [Help yourselves|Please, somebody take some|First ones of the year]
B: [Coming over with a bag|I'll trade you for {bake}|Oh, beautiful]
A: [Gate's open|Mind the slugs|Take the small ones, they're sweeter]

@climb 9-20
A: [Climbing {day}?|Who's in for {day}?|Wall on {day}?]
B: [Yes|Me|If my fingers recover]. [{time}?|I'll be there from {time}|I need to be done by nine]
C: [I'm still thinking about {route}|Bring tape, I'm out|I'll watch and give advice nobody asked for]
A: [See you by the mats|I've got tape|{route}, we meet again]

@climb 20-23
A: [Finally got|I got|Someone just flashed] {route}
B: [No way!|Yes!!|Get out]. [How did you do the start?|After how many goes?]
A: [Heel hook, then pray|About thirty, over {num} weeks|{name} told me to just stand up, and it worked]
B: [Annoyingly simple|I'm trying that on {day}|I was so close last time]

@climb 9-19
A: [They've reset the back wall|New routes are up|The big wall is closed until {day}]
B: [Any good?|Did they keep {route}?|Of course, the week I'm free]
A: [Lots of slopers, you'll hate it|They did, but moved the last hold|Looks great from the ground]

@climb 8-20
A: Does anyone have a spare [harness|belay device|pair of shoes, size 41|chalk bag] for {name} on {day}?
B: [I do|Think so, let me check the loft|They rent them for {price}]
A: [Amazing, thank you|Good to know|First-timer, so be nice]
B: [We're always nice|I'll save the easy ones]

@book 10-22
A: [Where is everyone|How are we all getting on] with {book}?
B: [Finished it on the train|Page {mins}, don't judge|I've read the back very carefully]
C: [Loving it|I don't trust the narrator|The first chapter took me three goes]
A: [We meet {day}, so no spoilers|Half the group hates it, which is promising|There's still time]

@book 18-22
A: {day} at mine, {time}. [There'll be {dish}|I'll do the wine if someone does cheese|Shoes off, cat permitting]
B: [Lovely, I'll bring {bake}|Can't wait|I'll be {mins} minutes late, start without me]
C: [I have opinions about the ending|I've made notes, sorry|Is it okay if I bring {name}?]
A: [The more the merrier|Save them for the table|You always have notes, that's why we like you]

@book 9-21
A: [Votes for the next one|Next book]: {book} or {book2}?
B: [{book}|The second one|Whichever is shorter]
C: [{book2}, please|{name} lent me that one and I loved it|I'm happy with either]
A: [{book2} wins|It's a tie, so I'm deciding: {book}|Ordering copies tonight, {price} each]

@football 9-20
A: [Who's in for {day}?|Numbers for {day}?|Need {num} more for {day}]
B: [In|Yes|I'm out, hamstring]
C: [In, and bringing {name}|In if we start on time for once|Maybe, ask me at lunch]
A: [That's enough, pitch is booked for {time}|Still one short|Bibs are clean, for the record]

@football 20-23
A: [Good game|What a finish|My legs are gone]
B: [That last goal was in|We need a keeper who isn't scared of the ball|{name} owes everyone an apology]
C: [It crossed the line|I blame the pitch|I've never run that much in my life]
A: [Same time next week|{price} each for the pitch, please|I'm icing everything]

@choir 9-21
A: [Rehearsal is|We're rehearsing] at {time} on {day}, [usual room|upstairs this time, the hall is flooded|and please bring a pencil]
B: [I'll be there|Is the piano tuned yet?|I've lost my copy of {song}]
C: [Spare copies in the blue folder|Tenors, we need you|I've been humming {song} for three days]
A: [See you all then|From bar forty, everyone, please look at it|Bring water and a kind attitude]

@choir 20-23
A: {song} [sounded gorgeous tonight|is finally coming together|needs work, but gently]
B: [I got shivers|The basses were showing off|I came in early again, sorry]
A: [We noticed. We forgive you|Give it until {day} and it's there|Sing it to {pet}, that's what I do|Hum it on the way to {cafe}]

@repair 8-18
T: [Hello, this is|Hi,] [about your booking for {day}|about {job}|a quick update]. [We can come at {slot}|Would {slot} suit you?|The part has arrived]
M: [{slot} is great, thank you|Yes, I'll be home|Could it be a little later?]
T: [No problem|See you then|I'll ring when I'm on the way]
M: [The bell is the second one down|Perfect, thanks|Thank you, much appreciated]

@repair 8-18
M: Hi, [sorry to bother you, but|quick question:] {job} is [making that noise again|leaking a little|not working at all]
T: [Can you send me a photo?|Is it hot when you touch it?|Turn it off at the wall and don't use it until I come]
M: [Done|Just sent one|It's off now]
T: [Ah, I know this one|That's an easy fix|I can pass by on {day}, around {slot}]
M: [That would be amazing|Brilliant, thank you|How much will it be, roughly?]
T: [About {price}, plus the part|Nothing if it's what I think it is|I'll tell you when I see it]

@repair 9-18
T: [All finished|Everything is ready|It's done]. [You can collect any time before {slot}|Total is {price}|I left the old part so you can see it]
M: [That was fast|Great, I'll come by {day}|Thank you so much]
T: [You're welcome|We close early on {day2}|Let me know if it happens again]

@study 9-22
A: [Did you understand|Can you explain] [question four|the last lecture|the reading for {day}|the bit about irregular verbs]?
B: [Barely|I did until I tried to write it down|Yes, I think]. [Want to go through it at {cafe}?|I'll send you my notes|{name} explained it well, ask there]
A: [You're saving my life|{slot} tomorrow?|Notes would be great]
B: [They're messy|I'll translate my handwriting|Deal]

@friend,food 10-21
A: [My starter is|The dough is] [alive|dead|climbing out of the jar|suspiciously quiet]
B: [Feed it and leave it somewhere warm|Smell test?|Give it until {day}]
A: [Smells like apples|Smells like regret|It's on the radiator with a tea towel on, like a guest]
B: [Then it's fine|Start again, I'll give you some of mine|You're a parent now]

@friend,food 11-21
A: What are you cooking [tonight|on {day}|for {name}]?
B: [{dish}, if I can find decent garlic|Thinking {dish}|Leftovers dressed up as {dish}]
A: [I want an invitation|Recipe, please|Add lemon at the end, trust me]
B: [There's a chair for you at {time}|It's not a recipe, it's a mood|I was going to ask about the lemon]

@friend,film 10-22
A: [Film night {day}?|Whose turn is it to choose?|I propose {film}]
B: [Yes. My place, the projector works again|I'm in|Not {film} again]
C: [I'll bring popcorn|Subtitles on, please|I have a very good suggestion and nobody will like it]
A: [{time} sharp, we never start on time|Democracy has failed, I'm choosing|Bring cushions]

@friend,home 9-21
A: [Saw a place|Went to see a flat|New listing] [near the canal|by the park|above a bakery]. [Two rooms, lots of light|Tiny kitchen, huge window|Fourth floor, no lift]
B: [How much?|Does it have a bath?|Is it damp?]
A: [More than I'd like|Less than the last one|It smelled of bread, I didn't check anything else]
B: [Go again in daylight|Take {name}, they spot everything|Ask about the heating]
A: [Second visit is {day} at {slot}|Good idea|I've already named the spare room]

@pt 9-22
A: [Oi! Tudo bem?|Então, como estás?|Olá, tudo bem contigo?]
B: [Tudo ótimo, e contigo?|Com sono, mas bem|Tudo, a trabalhar um bocadinho]
A: [Também. Vamos tomar um café {quando}?|Queria saber se vens jantar {quando}, vou fazer {prato}|Estive {onde} e lembrei-me de ti]
B: [Boa ideia!|Vamos sim, às {slot}?|Haha, manda foto]

@pt 11-21
A: [Trouxe|Fiz|Comprei] [pão de queijo|bolo de laranja|pastéis de nata] [para amanhã|para toda a gente|a mais, claro]
B: [Guarda um para mim|Que maravilha|Já estou a caminho]
A: [Está guardado|Se chegares antes de mim|Não prometo nada]

@pt 10-20
A: [Que chuva hoje|Que calor!|Está um dia lindo]. [Ficaste em casa?|Vamos à praia?|Levaste o guarda-chuva?]
B: [Nem me fales|Fiquei, a ler no sofá|Claro que não]
A: [Amanhã melhora|Aproveita|Então vem cá beber um chá]

@es 10-22
A: [¿Qué tal?|¡Hola! ¿Cómo andas?|Oye, ¿tienes un minuto?]
B: [Muy bien, ¿y tú?|Aquí, peleando con la impresora|Con mil cosas, pero dime]
A: [¿Cenamos el viernes?|¿Te acuerdas del sitio de las croquetas?|Mañana paso por tu barrio]
B: [¡Claro que sí!|Por supuesto, a las nueve|Avísame y bajo]

@es 11-21
A: [El niño|Mi madre|Mi hermana] [ha empezado a tocar el violín|quiere aprender inglés|ha hecho tortilla para doce]
B: [Qué ilusión|Pobres vecinos|Guárdame un trozo]
A: [Ya te contaré|Ven a verlo con tus propios ojos|Te mando una foto luego]

@fr 9-22
A: [Coucou !|Salut, ça va ?|Dis-moi,] [tu es libre samedi ?|on se voit cette semaine ?|tu as bien reçu ma lettre ?]
B: [Oui, avec plaisir|Pas samedi, mais dimanche oui|Oui ! Elle est sur le frigo]
A: [Parfait, à dimanche|Je passe vers onze heures|Je t'embrasse]
B: [À très vite|Bisous|Prends ton manteau, il pleut ici]

@fr 11-21
A: [J'ai raté|J'ai enfin réussi] [le gâteau de ma grand-mère|la mayonnaise|les crêpes]
B: [Encore ?|Bravo !|Trop de sucre ?]
A: [Pas assez de beurre, comme toujours|Une réussite totale|On ne saura jamais]

@it 9-22
A: [Ciao!|Ehi, come va?|Senti,] [ci vediamo domani?|sei già in stazione?|hai voglia di un gelato?]
B: [Sì, volentieri|Quasi, dieci minuti|Sempre]
A: [Perfetto, ti aspetto al bar|Il treno è in ritardo, tranquilla|Offro io]
B: [Grazie mille|A dopo|Non dirlo due volte]

@it 12-21
A: [Mia nonna dice che|Secondo mio padre] [la carbonara con la panna è un reato|non mangi abbastanza|devi venire a pranzo domenica]
B: [Ha ragione|Dille che arrivo|Non discuto mai con lei]
A: [Glielo dico subito|Porta il vino|Ti vuole già bene]

@de 9-22
A: [Hallo!|Na, wie geht's?|Kurze Frage:] [Hast du am Donnerstag Zeit?|Kommst du mit ins Kino?|Ist mein Schlüssel bei dir?]
B: [Ja, gerne|Leider nicht, nächste Woche?|Liegt auf dem Küchentisch]
A: [Super, ich freue mich|Du bist ein Schatz|Kein Stress]
B: [Bis dann|Ich bringe Kuchen mit|Schönes Wochenende]

@de 14-21
A: [Draußen regnet es schon wieder|Bei uns ist heute Stadtfest|Der Zug hat wieder Verspätung]
B: [Schon wieder?|Wie schön|Typisch]
A: [Ich trinke erst mal einen Tee|Ich melde mich später|Komm doch vorbei]

@uk 10-21
A: [Привіт! Як справи?|Доброго ранку!|Ти вже вдома?]
B: [Все добре, дякую|Так, щойно з роботи|Працюю, а ти?]
A: [Приходь на вечерю в суботу|У мене є яблучний пиріг|Сумую за нашими прогулянками]
B: [Із радістю|Залиш мені шматочок|Скоро побачимось]

@ja 9-22
A: [おはよう。|久しぶり!|今、大丈夫?] [今週末は空いてる?|駅に着いたよ|写真ありがとう]
B: [うん、土曜日なら大丈夫|すぐ行くね|こちらこそ、楽しかった]
A: [じゃあ、また連絡するね|待ってるよ|次は京都で会おう]

@ar 10-22
A: [مرحبا، كيف حالك؟|صباح الخير|أهلا، هل وصلت؟]
B: [الحمد لله، بخير|نعم، وصلت الآن|صباح النور]
A: [نلتقي يوم السبت؟|القهوة جاهزة|اشتقت إليك]
B: [بالتأكيد|أنا في الطريق|وأنا أيضا]

@friend,close,trip 9-22
A: [Guess who I bumped into|You'll never guess who I just met]: {name}, [from the flat on Mill Road|from that awful quiz team|with a baby and a beard]
B: [No! How are they?|I thought they'd moved to {city}|Small world]
A: [Really well|Moving to {city}, apparently|Exactly the same, just louder]
B: [We should all go to {place}|Say hi from me next time|That makes me feel ancient]

@friend,close 9-20
A: [Can I borrow|Do you still have|Any chance I could borrow] [your drill|the big pan|your tent|that folding table|your {thing}] [for {day}|this weekend]?
B: [Of course|Yes, come and get it|If you find it, it's yours]. [It's in the cellar|I'm home after {time}|{name} had it last]
A: [Thank you!|I'll bring it back in one piece|Swap you for some {bake}]

@friend,close,family 8-21
A: [Good luck today!|Thinking of you today|Fingers crossed for {slot}!]
B: [Thank you|I feel sick, but in a good way|I've ironed a shirt, so it must be serious]
A: [Breathe. You've done the work|Call me the second you're out|They'd be mad not to love you]
B: [I will|You're the best|Okay. Going in]

@friend,close 10-22
A: [I'm thinking of|Seriously considering|Talk me out of] [getting a dog|moving to {city}|learning the cello|running a half marathon|painting the hall yellow]
B: [Do it|Is this a {day} idea or a real idea?|You said this last spring]
A: [A real one|It's been three days and I still want to|I've made a spreadsheet, so yes]
B: [Oh, a spreadsheet. It's happening|Then I'll help|I'll bring the cake tin and the moral support]

@friend,close,trip 9-22
A: [Listening to|I've had] [that album you sent|{band} on repeat|the playlist from {city}] [all morning|on the train|while cleaning]
B: [Track four, right?|I knew you'd like it|It's the only thing keeping me going]
A: [Track four!|The one with the clarinet|I cried in the queue at {cafe}]

@friend,close,work 7-10
A: [Trains are a mess|There's a strike|The bridge is closed] [this morning|again], [leave early|go round by the park|I'm walking]
B: [Thanks for the warning|Already stuck in it|I'm working from home, bless you all]
A: [See you eventually|Good luck out there|I've got a podcast and low expectations]

@friend,close,trip,family 9-22
A: [Photos from {day} are up|Finally sorted the photos from {city}|Here's the one of us by {spot}|Found the one from {memory}]
B: [Oh, these are lovely|I look like a startled owl in all of them|Can you send me the one with {name}?]
A: [Sending it now|You look like someone who enjoyed {memory}|There are two hundred more, brace yourself]
B: [Framing that one|Thank you, really|I love that day]

@friend,close 12-22
A: Ugh. [Today was a lot|I've had a day|Can I complain for one minute?]
B: [Go on|Tell me|You've got two, special offer]
A: [Everything ran late and then I dropped the {dish}|{name} cancelled again|I was on hold for {mins} minutes and then it cut off]
B: [That's rubbish, I'm sorry|Do you want to come over?|Okay, that's officially unfair]
A: [Feeling better just writing it down|Thank you for listening|Is there wine at yours?]
B: [There's always wine|Any time|Bring socks, the floor's cold]

@private 9-18
T: [Hello, just confirming|A reminder of] our session on {day} at {slot}
M: [Thank you, I'll be there|Could we make it {slot2} instead?|Confirmed]
T: [That's fine|{slot2} works too|See you then]

@private 9-19
M: [I tried the exercise|I wrote the page you suggested|This week was easier]
T: [How did that feel?|Bring it with you on {day}, if you like|I'm glad to hear it]
M: [Strange, then good|Harder than I expected|I'd like to talk about it on {day}]

@private 9-18
M: [I may be|I'll be] about {mins} minutes late [today|on {day}], [the train is held up|I'm sorry]
T: [Take your time|That's all right, we'll start when you arrive|Thank you for letting me know]

@private 9-18
T: [I'm away next week|The office is closed on {day}|I have a conflict on {day}]. [Would {slot} the week after suit you?|Shall we move to {slot} on {day2}?]
M: [That works|Yes, thank you|A little later would be easier]
T: [I'll put it in the diary|Good, see you then|Let me check and write back tomorrow]

@private 10-19
M: [I slept properly this week|I said no to something on {day} and nothing bad happened|I went for the walk even though it was {weather}]
T: [That's worth noticing|Well done|Write it down before you explain it away]
M: [I will|Already did|Trying to]

@ceramics 9-18
T: [Hello from the studio!|Hi, it's Marina from the studio.] [Your {pot} is out of the kiln|Your {pot} has been glazed|We're firing on {day}]
M: [How did it come out?|Oh, exciting!|Did it survive?]
T: [Beautifully|A little wobbly, but it has character|The glaze ran a bit, I think you'll like it]
M: [I'll collect it on {day2}|Wobbly is what I was going for|Thank you, see you in class]

@ceramics 9-19
M: [Is there space|Any space] on the wheel [this {day}|on {day}]?
T: [Yes, from {slot}|Two places left at {slot}|Only at {slot}, I'm afraid]
M: [I'll take one|Put me down, please|{slot} is perfect]
T: [Done. Short nails and an old shirt|See you then|Bring a towel this time]

@ceramics 9-19
T: Class on {day} is [moved to {slot}|cancelled, the kiln is having a tantrum|full, but there's always a spot for you]
M: [Thanks for letting me know|No problem at all|Ha, understood]
T: [Your {pot} is drying on the top shelf|Please don't forget your apron|We have new clay, very soft, you'll love it]

@bike 9-18
M: Hi, [my {part} is making a noise|could you look at my {part}?|I think the {part} has given up]
T: [Bring it in any time before {slot}|We can look at it on {day}|Does it do it going uphill or all the time?]
M: [I'll come by on {day2}|Mostly uphill|Great, thank you]
T: [Probably just needs adjusting|We'll have a look while you wait|See you then]

@bike 9-18
T: [Your bike is ready|All done]. We [replaced|adjusted|cleaned] the {part}, [total is {price}|no charge this time|come back if it squeaks]
M: [Thank you so much|That was quick|Brilliant, I'll be there by {slot}]

@vet 9-18
T: [Reminder:|Good morning.] Miso has [a check-up|a vaccination|an appointment] on {day} at {slot}
M: [Thank you, we'll be there|Could we come a bit later?|Confirmed, thanks]
T: [Please bring the blue booklet|No food for two hours before, please|See you both then]

@vet 9-18
M: Hello, Miso [won't touch breakfast|is limping a little|has eaten part of a sock]. [Should I be worried?|Can we come in today?]
T: [Is Miso drinking normally?|Come in at {slot} and we'll take a look|Keep an eye on it tonight and ring us tomorrow]
M: [Yes, drinking and complaining as usual|Thank you, on our way|Will do]

@uk 10-21
A: [Дивися, що є|Маю новину|Уяви собі]: [у нас нарешті весна|відкрили нову пекарню|квитки вже є]
B: [Чудово!|Не може бути|Коли їдемо?]
A: [Розкажу ввечері|Приїжджай і побачиш|У суботу зранку]

@ja 9-22
A: [今日は寒いね|ラーメン食べに行かない?|新しいカフェを見つけたよ]
B: [いいね、行こう|本当?|何時にする?]
A: [七時に駅前で|写真を送るね|またあとで連絡する]

@ar 10-22
A: [الجو جميل اليوم|عندي خبر جميل|جربت الوصفة الجديدة]
B: [أخبرني|ما شاء الله|احفظ لي قطعة]
A: [سأتصل بك مساء|تعال لزيارتنا|كانت لذيذة جدا]

@friend,close,trip,family 9-22
A: [Did you hear?|Have you heard?|News:|Breaking news:] {name} {gossip}
B: [No!|Of course.|I'm sorry, what?|Since when?] [Who told you?|I saw them {day} and they said nothing|That explains the {thing}]
A: [{name2} did|Heard it at {cafe}|It came up over {dish}]. [I had to sit down|I have so many questions|I'm oddly proud]

@friend,close,trip 9-22
A: [So,|Well,|Today in my life:|You'll like this:] {mishap}
B: [Nooo|Haha, stop|Please tell me someone filmed it]. [Are you alright?|That's worse than {memory}|I needed that today]
A: [Only my pride|I'm telling everyone before {name2} does|I'm laughing now, I wasn't at {slot}]

@friend,close,trip,film,food 10-23
A: [Controversial, but|I'll say it:|Hear me out:] {opinion}
B: [Wrong|Finally, someone said it|I need to think about that]. [{name} would fight you|Next you'll tell me {opinion2}|Write it on the wall]
A: [I stand by it|And {opinion3}, while we're here|I'll defend it over {dish}]

@friend,close,trip,family 9-23
A: [I was just thinking about|Do you remember|Still laughing about|Somebody mentioned] {memory}
B: [I'll never forget it|My shoes never recovered|{name} still tells it wrong]. [We were so hungry|It gets longer every year|I've got a photo by {spot} somewhere]
A: [Find it!|Send it to {name2}|We should go back]. [I can still taste the {dish}|Same people, better weather|I'd do it all again on {day}]

@friend,close,family 9-20
A: [I'm finally going to|Today I will|Somebody make me] {chore}
B: [You said that on {day}|Proud of you|I'll believe it when I see it]. [I still have to {chore2}|Reward yourself with {bake}|Set a timer for {mins} minutes and see]
A: [Done! Took {mins2} minutes, after a year of dreading it|I got distracted and made {dish}|Halfway, and I've found my {thing}]

@trip 9-22
A: [Meeting point|Where are we meeting]: {spot} or {cafe}?
B: [{spot}, it's easier to find|{cafe}, I need something hot|Wherever {name} can't get lost]
C: [I'm already at {spot2}, is that wrong?|{mins} minutes away|Save me a seat in the shade]
A: [{cafe} it is, {slot}|Stay there, we'll come to you|{slot} sharp, I'm bringing {bake}]

@trip 9-22
A: [Trip idea|Hear me out]: {city}, [four days|a long weekend|by train], [separate rooms for the snorers|one big kitchen|nobody plans anything]
B: [Yes|I'm in if there's {dish}|Only if we do {city2} as well]
C: [Isn't that where {name} lives now?|I could do any time after the {slot} call on {day}|What's the weather like there?]
A: [I'll look at trains on {day}|There's a place by {spot} for {price} a night|Making a list. {name} is not in charge of maps this time]

@trip 9-22
A: [Packing question|Before I zip the bag]: do I need [a {thing}|my {thing}|proper shoes and a {thing}]?
B: [Always|No, there are three at the flat|Only if it's {weather}]
C: [I'm bringing two|Last time you forgot your {thing2}|We all shared one in {city} and survived]
A: [In it goes|Leaving it|Fine, but {name} is carrying it]

@trip 9-23
A: [Kitty update|Money update]: {name} put in {price}, I paid {price2} for the {dish}
B: [I've got the {bake}, so call it even|Add {price3} from me for the taxi|I trust you, but I don't trust {name}]
C: [Can we round it up?|Who bought the {thing}?|I still owe you for {city}]
A: [Sheet is updated|All square after {day}|That one's on the house]

@trip,friend,close 8-22
A: [Reporting live from|Greetings from|I'm at] {spot}. [It's {weather}|There's {sight}|I've already had {num} coffees]
B: [Jealous|Send a picture|I'm at my desk, thank you]. [Is {place} still open?|Say hi to {name}|Bring me {bake}]
A: [Closed on {day}s, tragically|Will do|If there's any left by {slot}]

@family 9-21
T: [Your cousin|Next door's|My old friend] {name} {gossip}
M: [Good for them|Really?|How did Gran take it?]
T: [She said it's about time|I sent a card and some {bake}|We're all being very supportive]. [Are you eating?|Come over {weekend}|You left your {thing} here, by the way]
M: [I'm eating {dish} right now|I'll come on {day}|Keep it until then]

@family 9-21
T: [Do you want|Would you use|Shall I keep] [this {thing}|the big pan|Gran's {thing}]? [I'm clearing out|It was in the loft|There are two]
M: [Yes please|I've got one, thank you|What state is it in?]
T: [A bit dusty|It'll be here on {day}|{name} will take it if you don't]
M: [Then I definitely want it|Give it to {name}|You're the best]

@family 9-20
A: [Making|I'm making] {dish} on {day}. [Who's eating?|How many are we?|{num} of us so far]
B: [Me|Me, and {name} if that's okay|Save me some, I'm in {city}]
A: [There's always enough|I'll do extra {bake}|It'll be on the table at {time}]

@choir 9-21
A: [Could someone|Can anybody] [bring the {thing} from the hall|print {song}|open up at {time}] on {day}?
B: [I can|{name} has the key|If nobody else can]. [I'm coming straight from {cafe}|I'll be {mins} minutes early anyway|Is it still {song2} first?]
C: [I've got {song2} by heart now|Bringing {bake}|My voice is gone, but I'll turn pages]
A: [You're all wonderful|Then we start with {song2}|{name}, please rest that voice]

@choir 9-22
A: [Concert idea|For the summer programme]: {song}, then {song2}, then {bake} for everyone
B: [In that order?|I'd come for the {bake} alone|Can we do it in {city}? There's a lovely chapel]
C: [{name} should take the solo|My aunt still talks about {song} from last year|Only if the basses learn {song2}]
A: [Let's try it on {day}|I'll ask about the hall, it's about {price} an hour|Vote at the break]

@climb 9-21
A: [Watched {name} on|Still can't do|Dreaming about] {route}. [The start is the whole problem|It's all in the hips|My forearms are jelly]
B: [Try the left foot higher|It took me {num} tries on {day}|There's a trick, ask {name2}]
A: [{day2}, then|I'll try it before I'm tired|Bring {bake}, I'll need it]

@climb 9-20
A: [Outdoor day on {day}?|Real rock this {weekend}?] [Forecast says {weather}|{name} has a car and {num} seats|The one near {city}]
B: [Yes, I'll bring the rope|If it's dry by {slot}|I'm in, I'll make {dish} for after]
A: [Leaving at {slot} from {spot}|Perfect|Bring a {thing}, it gets cold]

@football 9-21
A: {name} [can't make {day}|is stuck in {city}|has done an ankle]. [Anyone know a replacement?|We're down to {num}|Who can go in goal?]
B: [My neighbour {name2} plays|I can do goal, but I'm {mins} minutes late|Ask the {time} lot]
C: [I'm there from {time}|Same time, same {place}?|I'll bring oranges like it's 1998]
A: [Good, that's {num2}|Thank you, bibs are in my {thing}|Pitch is {price} each this time]

@football 20-23
A: [Man of the match|Player of the week]: {name}, [for the header|for bringing {bake}|for not fighting the referee]
B: [Robbed|Deserved|Worst decision since {city}]. [I ran {num} kilometres|I scored with my knee|My own {pet} plays better]
C: [See everyone at {place}|I need ice and {dish}|{mishap}, so I'm resting on {day}]

@work 9-17
A: [Quick question|Small thing] about the {doc}: [do we mention {client}?|is {price} the final number?|who signs it off, {name}?]
B: [Yes, on page {mins}|{name} knows, I'll ask|Not until {day}]. [I'd keep it short|It changed after {bug} broke|I'll add a line]
A: [Got it|Then I'll wait until {day}|Good, sending it to {client} at {slot}]

@work 9-18
A: {client} [asked about|loved|had questions about] [the {doc}|{bug}|our idea for {day}]
B: [What did you say?|That's a first|Good questions or bad questions?]
A: [That {name} would ring them at {slot}|Good ones, mostly about {bug}|I said {day}, please don't make me a liar]
B: [I'll have it by {day2}|Understood. Moving the {doc2} to next week|I can join the call for {mins} minutes]

@work 9-17
A: [{name} is off {day}|I'm out on {day}|We're short on {day}]. [Can you cover the {slot} with {client}?|Who's watching {bug}?|The {doc} still needs an owner]
B: [I can take it|If someone does the {doc2} for me|Happy to]
A: [Thank you, I owe you {bake}|Deal|I'll put it on the board]

@neighbours 8-21
A: [Has anyone lost|Whose is] [a {thing}|{pet}|a parcel from {city}]? [It's on the stairs|It's by the letterboxes|Found by {spot}]
B: [Not mine|That's {name}'s, third floor|Mine! I've been looking since {day}]
C: [Lovely {thing}, if nobody claims it|Somebody left {bake} there last week too|I'll knock on {name}'s door]
A: [Leaving it on the hook until {day2}|Mystery solved|I'll keep it safe until {slot}]

@neighbours 9-20
A: [The builder comes|They're fixing the roof|Someone will look at {job}] on {day} at {slot}
B: [I can let them in|Will it be noisy? I have a call at {slot2}|Is it the same one who {gossip}?]
C: [Finally|I'll move my bike|Tell them about {job2} too]
A: [Thanks, both|It should take {mins} minutes, so all day|I'll make {bake} for the survivors]

@book 9-22
A: [Page {mins} of|Just finished|Three chapters into] {book} and [I miss {name} already|it reminds me of {memory}|I've changed my mind about everything]
B: [Told you|It's no {book2}|Don't say more, I'm on page {price}]
C: [I read it in one go at {cafe}|{name} says {opinion}, which is basically the plot|I'm two books behind, bring {bake}]
A: [Discuss on {day}|I need an hour just for the ending|I'm lending my copy to {name}]

@friend,food 9-22
A: [Second attempt at|Made] {bake} [with rye|with half the sugar|from {name}'s recipe]. [{mishap}, but it's edible|It rose like a dream|It looks like a hat]
B: [Did you let it rest {mins} minutes?|I want the one that looks bad|Mine is {weather} inside]
A: [I waited until {slot}|Come by {day}|I'm calling it {pet}]

@friend,film 14-23
A: {film} is on at {time} on {day}. [{price} a ticket|{name} has a card for free popcorn|At the little cinema by {spot}]
B: [Yes|Isn't that the one {name} hated?|Only if we eat at {place} first]
A: [Exactly why I want to see it|Booking {num}|Meet at {spot} at quarter to]

@friend,home 9-21
A: [The new flat|My place|The landlord] [has a noise|has a smell|has one flaw]: [{job}|the neighbour who {gossip}|a {thing} nobody will claim]
B: [Charming|Ask for {price} off the rent|It could be worse, remember {memory}]
A: [It has {spot} right outside, I forgive everything|I'll {chore} and then complain|Come and see it on {day}, I'll make {dish}]

@friend,study 9-22
A: [Revision plan|Study plan]: {cafe}, {day}, {slot}, [no phones|{bake} as a reward|{num} chapters]
B: [In|I'll bring my notes and a {thing}|Can we start with the bit about {city}?]
A: [Yes|We start with whatever hurts most|{mins} minutes on, {mins2} off]

@friend,close 9-22
A: [Recommend me|I need] [something to read|something to cook|somewhere for a weekend]. [Nothing sad|Nothing over {price}|{name} is no help]
B: [{book}|{dish}, the slow way|{city}, in the off season]. [Changed my {day}s|{name2} swears by it|Trust me and don't look it up]
A: [Done|Trying it on {day2}|If I hate it, you owe me {bake}]

@pt,close 10-22
A: [Encontramo-nos|Vemo-nos] {quando} {onde}?
B: [Pode ser, às {slot}|Combinado, levo {prato}|Se não chover]
A: [Perfeito|Então até lá|Eu levo o pão, tu levas o vinho]
B: [Até já|Não te atrases|Combinado, {slot2} em ponto]

@pt 10-21
A: [Fiz|Estou a fazer|Aprendi a fazer] {prato}. [Queres provar?|Ficou uma maravilha|Queimei metade]
B: [Guarda-me um prato|Passo aí {quando}|Outra vez? Que inveja]
A: [Há que chegue para todos|Vem antes que acabe|Trago-te um bocado {quando}]

@pt 9-22
A: [Sabes quem vi|Adivinha quem encontrei] {onde}? {name}!
B: [A sério? Como está?|Não acredito|Há quanto tempo!]
A: [Na mesma|Mandou-te um abraço|Quer combinar {prato} {quando}]
B: [Boa ideia|Diz que sim|Então marca {quando}]
"""

CLOSERS = {
    "default": ["Haha", "Perfect", "Love it", "Deal", "Exactly", "Thank you!", "Great", "Same", "Ok!", "Brilliant", "See you soon",
                "👍", "😂", "❤️", "Hahaha", "Sounds good", "Can't wait", "True", "Amazing", "Ha, fair enough", "Noted", "Yes!!", "🙌"],
    "work": ["Thanks!", "Great, thank you", "Sounds good", "👍", "Will do", "Perfect, thanks", "Noted", "Appreciated"],
    "service": ["Thank you", "Thanks again", "Ok", "👍", "Great", "See you then"],
    "private": ["Thank you", "See you then"],
    "pt": ["Combinado", "Beijinhos", "Boa!", "Até já", "Obg!", "Valeu!", "Haha pois é"],
    "es": ["¡Genial!", "Un abrazo", "Jajaja", "Vale", "¡Hasta luego!"],
    "fr": ["Merci !", "Super", "Haha oui", "Bisous", "D'accord"],
    "it": ["Grazie!", "Perfetto", "Ahah", "A presto", "Va bene"],
    "de": ["Danke!", "Super", "Bis bald", "Haha, genau", "Alles klar"],
    "uk": ["Дякую!", "Добре", "До зустрічі"],
    "ja": ["ありがとう", "了解!", "またね"],
    "ar": ["شكرا", "تمام", "إلى اللقاء"],
}
