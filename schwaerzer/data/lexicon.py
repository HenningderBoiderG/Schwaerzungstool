"""Lexika für die lokale deutsche Namenserkennung.

Die Listen sind bewusst breit (deutsch + in Deutschland häufige internationale
Vornamen). Sie dienen als Evidenz, nicht als abschließende Liste: Namen, die nicht
enthalten sind, werden über Kontext (Anrede, Signatur, Beschriftungen, KI) erkannt.
"""
from __future__ import annotations

import unicodedata

_FIRST = """
Aaron Abdul Abdullah Achim Adam Adele Adelheid Adolf Adrian Adriana Agata Agathe Agnes Ahmad Ahmed Aileen Aisha Alan Albert
Alberto Albrecht Aleksandra Alena Alessandro Alessia Alex Alexa Alexander Alexandra Alexandros Alexej Alfons Alfred Ali Alice
Alicia Alina Aline Alisa Alma Alois Amelie Amelia Amir Amira Ana Anastasia Andre André Andrea Andreas Andrej Andrzej Angela
Angelika Angelina Anika Anita Anja Anke Ann Anna Annabell Annabelle Anne Annegret Anneliese Annemarie Annett Annette Anni Annika
Ansgar Anton Antonia Antonio Arda Arik Armin Arne Arnd Arndt Arno Arnold Arthur Artur Astrid Aurelia Axel Aylin Ayse Ayşe Bärbel
Barbara Bastian Beate Beatrice Beatrix Ben Benedikt Benjamin Benno Bernd Bernhard Berthold Bettina Bianca Bianka Birgit Björn
Bodo Boris Brigitte Britta Bruno Burak Burkhard Can Carina Carl Carla Carlo Carlos Carmen Carola Carolin Caroline Carsten
Catharina Cedric Celina Cem Chantal Charlotte Chiara Chris Christa Christel Christian Christiane Christina Christine Christoph
Christopher Claas Clara Claudia Claudio Claus Clemens Constantin Conrad Cora Cornelia Cornelius Corinna Dagmar Dalia Damian
Daniel Daniela Danielle Danny Dario Darius David Deborah Deniz Denis Dennis Detlef Detlev Diana Dieter Dietmar Dietrich Dimitri
Dirk Dominik Dominika Dora Doris Dorothea Dorothee Edgar Edith Eduard Egon Ekaterina Elena Eleni Elfriede Elias Elif Elisa
Elisabeth Elke Ella Ellen Elli Elena Elmar Elsa Else Emil Emilia Emilie Emily Emine Emir Emma Emre Enrico Erhard Eric Erich Erik
Erika Erna Ernst Erwin Esra Esther Eugen Eva Evelyn Ewa Fabian Fabienne Fabio Farah Fatih Fatima Fatma Felix Ferdinand Filip
Finja Finn Florian Franca Frank Franka Franz Franziska Frauke Frederik Frida Frieda Friedhelm Friedrich Fritz Gabi Gabriele
Gaby Georg Georgios Gerald Gerd Gerda Gerhard Gerlinde Gernot Gert Gertrud Gisela Giulia Giuseppe Gregor Greta Gudrun Guido
Günter Günther Gunter Gustav Hakan Hamza Hanna Hannah Hannelore Hannes Hans Hansjörg Harald Hartmut Hasan Hassan Hauke Heike
Heiko Heinrich Heinz Helena Helene Helga Helge Helmut Helmuth Hendrik Henning Henri Henrik Henry Herbert Hermann Hildegard
Hilde Holger Horst Hubert Hugo Hüseyin Ibrahim Ida Ilka Ilona Ilse Ina Ines Inga Inge Ingeborg Ingo Ingrid Irene Iris Irina
Irmgard Isabel Isabell Isabella Isabelle Ivan Ivana Jakob Jacob Jan Jana Janina Janine Jannik Jannis Janosch Jasmin Jasper Jean
Jennifer Jens Jeremias Jessica Jesko Joachim Jochen Johann Johanna Johannes John Jonas Jonathan Jörg Jörn Josef Joseph Josephine
Josefine Joshua Jovana Judith Jule Julia Julian Juliane Julius Jürgen Justus Jutta Kai Kaja Kalle Karin Karina Karl Karla
Karlheinz Karolina Karsten Katarina Katarzyna Katharina Kathrin Katja Katrin Kemal Kerstin Kevin Kilian Kim Klara Klaus Knut
Konrad Konstantin Kristin Kristina Kurt Lara Larissa Lars Laura Lea Leah Lena Lennart Leni Leo Leon Leonard Leonie Leopold Liam
Lili Lilli Lina Linda Linus Lisa Lothar Lotta Lotte Louis Louisa Luca Lucas Lucia Luis Luisa Luise Lukas Luna Lutz Lydia Maike
Malte Manfred Mandy Manuel Manuela Marc Marcel Marco Marcus Mareike Maren Margarete Margit Margot Margret Maria Marian Marianne
Marie Marina Mario Marion Marius Marek Mark Marko Markus Marlene Marta Martha Martin Martina Mathias Mathilda Matthias Mats
Mattis Max Maxi Maxim Maximilian Mehmet Meike Melanie Melina Melissa Merle Mia Michael Michaela Michel Michelle Mike Mila Milan
Mina Mira Mirco Mirko Miriam Mohamed Mohammad Mohammed Monika Moritz Murat Mustafa Nadine Nadja Natalia Natalie Nathalie Nele
Nick Nico Nicola Nicolas Nicole Niklas Nikola Nikolai Nikolaus Nils Nina Noah Norbert Nora Norman Ole Olaf Olga Oliver Olivia
Omar Oskar Otto Pascal Patricia Patrick Paul Paula Pauline Peer Peggy Peter Petra Philipp Philippa Pia Pierre Piotr Rainer
Ralf Ralph Ramona Raphael Rebecca Rebekka Regina Reiner Reinhard Reinhold Renate René Rene Richard Rita Robert Robin Roland
Rolf Roman Ronald Ronja Rosemarie Rudi Rudolf Rüdiger Ruth Sabine Sabrina Sahra Sami Samuel Sandra Sara Sarah Sascha Sebastian
Selin Selina Sergej Siegfried Sigrid Silke Silvia Simon Simone Sina Sinan Sofia Sofie Sonja Sophia Sophie Stefan Stefanie
Steffen Steffi Stephan Stephanie Susanne Svea Sven Svenja Swen Sybille Sylvia Tamara Tanja Tatjana Thea Theo Theodor Thomas
Thorsten Tilo Tim Timo Timm Tina Tobias Tom Tomasz Toni Torsten Udo Ulf Ulla Ulrich Ulrike Uta Ute Uwe Valentin Valentina
Valerie Vanessa Vera Verena Veronika Victoria Viktor Viktoria Vincent Volker Waldemar Walter Walther Wendelin Werner Wiebke
Wilfried Wilhelm Willi Willy Winfried Wojciech Wolfgang Xaver Yannick Yasemin Yusuf Yvonne Zeynep Zoe Zoé Zofia
Hans-Peter Hans-Jürgen Karl-Heinz Klaus-Dieter Anna-Lena Eva-Maria Marie-Luise Hans-Joachim Hans-Dieter Ann-Kathrin
Ann-Christin Lisa-Marie Jan-Hendrik Jan-Erik Hans-Georg Karl-Otto Heinz-Werner Rose-Marie
"""

# Vornamen, die zugleich häufige Wörter/Monate sind -> geringere Konfidenz
AMBIGUOUS_FIRST = {
    "August", "Frank", "Ernst", "Mark", "Will", "Wolf", "Rose", "Grit", "Heide", "Kim", "Can", "Hugo",
    "Tim", "Tom", "Max", "Ben", "Paris", "Florenz", "Christian", "Gabi", "Henry", "Mira", "Luna",
    "Ella", "Mia", "Lotte", "Else", "Fritz", "Hilde", "Ida", "Ina", "Leo", "Nick", "Toni", "Emir",
    "Arda", "Deniz", "Sami", "Ali", "Cem",
}
# "Max", "Ben", "Tim", "Tom" sind als Vornamen sehr häufig; als Wörter selten großgeschrieben.
AMBIGUOUS_FIRST -= {"Max", "Ben", "Tim", "Tom", "Christian", "Henry", "Mia", "Ali", "Leo", "Nick", "Toni"}

_SUR = """
Müller Schmidt Schneider Fischer Weber Meyer Meier Mayer Maier Wagner Becker Schulz Hoffmann Schäfer Koch Bauer Richter Klein
Wolf Schröder Neumann Schwarz Zimmermann Braun Krüger Hofmann Hartmann Lange Schmitt Werner Schmitz Krause Meier Lehmann Schmid
Schulze Maier Köhler Herrmann König Walter Mayer Huber Kaiser Fuchs Peters Lang Scholz Möller Weiß Jung Hahn Schubert Vogel
Friedrich Keller Günther Frank Berger Winkler Roth Beck Lorenz Baumann Franke Albrecht Schuster Simon Ludwig Böhm Winter
Kraus Martin Schumacher Krämer Vogt Stein Jäger Otto Sommer Groß Seidel Heinrich Brandt Haas Schreiber Graf Schulte Dietrich
Ziegler Kuhn Kühn Pohl Engel Horn Busch Bergmann Thomas Voigt Sauer Arnold Wolff Pfeiffer Ernst Hübner Kühne Götz Lindner
Michel Barth Jansen Menzel Franz Kraft Böttcher Ott Schuhmacher Wendt Herzog Seifert Hein Schreiner Hesse Witt Schulze Keil
Brinkmann Fiedler Kuhlmann Kramer Thiel Vetter Rau Petersen Kunz Gerlach Stephan Marx Lehmann Dittrich Schlegel Wiese
Mustermann Musterfrau Beispiel Ackermann Adler Arndt Bach Bader Bartsch Baum Bayer Beyer Behrens Bender Bischoff Blum Bock
Bode Böhme Brand Brauer Brenner Buchholz Buck Burger Busse Dahm Decker Diehl Dörr Ebert Eckert Engelhardt Erdmann Falk Fink
Fleischer Forster Förster Frey Fritsch Fritz Funk Gärtner Geiger Giese Glaser Göbel Grimm Gruber Haase Hammer Hansen Hartung
Haupt Heinz Heller Henning Hermann Hertel Hildebrandt Hinz Hoppe Hummel Husmann Jahn Janssen Kaufmann Kirchner Klose Knapp
Koch Kolb Konrad Kopp Köster Kurz Lenz Link Lutz Mack Marquardt Martens Maurer Meißner Mertens Merz Nagel Nowak Oswald Pape
Paul Popp Prinz Pütz Raab Reich Reichert Reuter Riedel Ritter Rose Rudolph Runge Sander Schade Scharf Schenk Schilling Schlüter
Schott Schütz Schütte Schwab Seitz Siebert Sievers Sommer Specht Stahl Stark Steffen Steiner Stoll Strauß Thiele Ullrich Unger
Voß Wagener Walther Weis Weiss Wenzel Westphal Wilke Will Winkelmann Wirth Witte Wolter Zander Zimmer Yılmaz Yilmaz Kaya Demir
Şahin Sahin Çelik Celik Öztürk Ozturk Aydın Aydin Arslan Doğan Dogan Kılıç Kilic Kowalski Nowak Wiśniewski Lewandowski
Kowalczyk Kamiński Zieliński Ivanov Petrov Smirnow Rossi Russo Ferrari Esposito Bianchi Romano Popescu Nguyen Tran Pham
"""

# Nachnamen, die zugleich häufige deutsche Wörter sind
AMBIGUOUS_SUR = {
    "Koch", "Bauer", "Fischer", "Schneider", "Weber", "Wagner", "Becker", "Schäfer", "Richter", "Wolf", "Jäger", "Braun",
    "Weiß", "Schwarz", "Lange", "Klein", "Groß", "Fuchs", "Vogel", "Hahn", "Berg", "Busch", "Graf", "König", "Kaiser",
    "Winter", "Sommer", "Engel", "Kühn", "Jung", "Lang", "Stein", "Horn", "Herzog", "Hammer", "Nagel", "Ritter", "Prinz",
    "Rose", "Scharf", "Stark", "Kurz", "Reich", "Mack", "Link", "Martin", "Simon", "Thomas", "Paul", "Frank", "Ernst",
    "Otto", "Will", "Kraft", "Baum", "Adler", "Falk", "Specht", "Stahl", "Kramer", "Krämer", "Marx", "Schreiber",
    "Schuster", "Fleischer", "Gärtner", "Glaser", "Maurer", "Brauer", "Brenner", "Zimmer", "Beispiel",
}

# Anrede-Token
SALUTATIONS = {"Herr", "Herrn", "Frau", "Frauen", "Fr.", "Hr.", "Hrn.", "Frl.", "Fräulein", "Mr.", "Mr", "Mrs.", "Mrs",
               "Ms.", "Ms", "Mme.", "Madame", "Monsieur", "Signora", "Signor", "Señor", "Señora"}

# Rollen-/Funktionsbezeichnungen, die zwischen Anrede und Namen stehen können
ROLE_WORDS = {
    "Kollege", "Kollegin", "Bürgermeister", "Bürgermeisterin", "Oberbürgermeister", "Oberbürgermeisterin", "Präsident",
    "Präsidentin", "Minister", "Ministerin", "Direktor", "Direktorin", "Doktor", "Pfarrer", "Pfarrerin", "Vorsitzende",
    "Vorsitzender", "Abgeordnete", "Abgeordneter", "Staatsanwalt", "Staatsanwältin", "Rechtsanwalt", "Rechtsanwältin",
    "Anwalt", "Anwältin", "Notar", "Notarin", "Botschafter", "Botschafterin", "Kanzler", "Kanzlerin", "Pastor",
    "Pastorin", "Kommissar", "Kommissarin", "Landrat", "Landrätin", "Geschäftsführer", "Geschäftsführerin", "Chef",
    "Chefin", "Senator", "Senatorin", "Konsul", "Konsulin", "Oberarzt", "Oberärztin", "Chefarzt", "Chefärztin",
    "Steuerberater", "Steuerberaterin", "Professor", "Professorin", "Ingenieur", "Ingenieurin", "Magister",
    "Vorstand", "Vorständin", "Prokurist", "Prokuristin", "Gerichtsvollzieher", "Gerichtsvollzieherin",
}

# Großgeschriebene Funktionswörter, Monate, Wochentage, Geschäftswörter: nie Teil eines Namens
STOPWORDS = set("""
Ich Du Er Sie Es Wir Ihr Ihnen Ihre Ihren Ihrem Ihrer Ihres Sein Seine Mein Meine Unser Unsere Dein Euer Man Mir Mich Uns
Der Die Das Den Dem Des Ein Eine Einen Einem Einer Eines Kein Keine Dieser Diese Dieses Diesen Jener Welche Welcher
Und Oder Aber Doch Denn Sondern Sowie Bzw Bzw. Mit Ohne Bei Von Vom Zu Zum Zur Für Über Unter Auf In Im An Am Aus Nach Vor
Seit Bis Als Wie Wenn Dass Daß Da So Auch Noch Schon Nur Bitte Danke Vielen Dank Gruß Grüße Grüßen Gruss Grüsse Herzliche
Freundliche Beste Liebe Lieber Liebes Sehr Geehrte Geehrter Geehrten Hallo Hi Moin Guten Tag Morgen Abend Damen Herren
Januar Februar März Maerz April Mai Juni Juli August September Oktober November Dezember Jan Feb Mär Apr Jun Jul Aug Sep
Sept Okt Nov Dez Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonnabend Sonntag Heute Gestern Morgen
GmbH AG KG OHG UG Co Co. KGaA SE eG eV Ltd Inc Corp LLC Holding Gruppe Group Bank Sparkasse Volksbank Raiffeisenbank Postbank
Commerzbank Straße Strasse Str Weg Platz Allee Gasse Tel Telefon Fax Telefax Mobil Handy E-Mail Email Mail Internet Web Www
Seite Datum Betreff Re Aw Wg Fw Rechnung Vertrag Kunde Kundin Projekt Abteilung Team Vertrieb Einkauf Verkauf Marketing
Personal Buchhaltung Leitung Geschäftsführung Geschäftsführer Vorstand Aufsichtsrat Amtsgericht Registergericht Handelsregister
HRB HRA USt-IdNr Steuernummer IBAN BIC Konto Kontonummer BLZ Anlage Anlagen Kopie Hinweis Hinweise Anschrift Adresse
Ansprechpartner Ansprechpartnerin Kontakt Name Vorname Nachname Unterschrift Ort Datum Uhr Nr Nr. Nummer Summe Gesamt Betrag
Euro EUR Mitarbeiter Mitarbeiterin Abs Absender Empfänger Postfach Deutschland Germany Österreich Schweiz Europa
Ja Nein Hier Dort Alle Allen Jeder Jede Jedes Mehr Weitere Weiteren Neue Neuen Neuer Erste Ersten Zweite Letzte
Sehr Gut Herzlich Mfg MfG Hochachtungsvoll Regards Kind Best Dear Thanks Thank You Yours Sincerely Cheers
Anbei Beiliegend Gerne Leider Natürlich Selbstverständlich Wichtig Info Information Informationen Frage Fragen Antwort
Anfrage Angebot Auftrag Bestellung Lieferung Zahlung Mahnung Kündigung Termin Termine Besprechung Meeting Protokoll
Universität Hochschule Institut Klinik Klinikum Krankenhaus Praxis Kanzlei Stadt Gemeinde Landkreis Land Bund Ministerium
Herr Herrn Frau Frauen Dr Dr. Prof Prof.
""".split())

# Begrüßungs-/Grußformeln vor einer Anrede (für Anredespannen)
GREETINGS = [
    "Sehr geehrter", "Sehr geehrte", "Sehr geehrten", "Geehrter", "Geehrte", "Lieber", "Liebe", "Liebes", "Hallo",
    "Guten Tag", "Guten Morgen", "Guten Abend", "Grüß Gott", "Servus", "Moin", "Hi", "Dear", "Hello",
    "An", "An die", "z. Hd.", "z.Hd.", "zu Händen", "zu Händen von", "c/o", "Zu Händen",
]

CLOSINGS = [
    "Mit freundlichen Grüßen", "Mit freundlichen Grüssen", "Mit freundlichem Gruß", "Mit freundlichem Gruss",
    "Freundliche Grüße", "Freundliche Grüsse", "Viele Grüße", "Viele Grüsse", "Beste Grüße", "Beste Grüsse",
    "Herzliche Grüße", "Herzliche Grüsse", "Liebe Grüße", "Liebe Grüsse", "Schöne Grüße", "Mit besten Grüßen",
    "Mit herzlichen Grüßen", "Mit kollegialen Grüßen", "Hochachtungsvoll", "MfG", "LG", "VG", "Gruß", "Grüße",
    "Best regards", "Kind regards", "Regards", "Best", "Sincerely", "Yours sincerely", "Cheers",
    "i. A.", "i.A.", "i. V.", "i.V.", "ppa.", "gez.", "Unterschrift:",
]


def _norm(s: str) -> str:
    return fold(s)


def fold(s: str) -> str:
    """Vergleichsform: Kleinbuchstaben, Umlaute -> ae/oe/ue, ß -> ss, Akzente entfernt."""
    s = s.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


FIRST_NAMES = {n for n in _FIRST.split()}
FIRST_NAMES_FOLDED = {fold(n) for n in FIRST_NAMES}
SURNAMES = {n for n in _SUR.split()}
SURNAMES_FOLDED = {fold(n) for n in SURNAMES}
STOPWORDS_FOLDED = {fold(w.rstrip(".")) for w in STOPWORDS}
ROLE_WORDS_FOLDED = {fold(w) for w in ROLE_WORDS}


def is_first_name(token: str) -> bool:
    if not token:
        return False
    f = fold(token)
    if f in FIRST_NAMES_FOLDED:
        return True
    # Doppelvornamen: Hans-Peter, Anna-Lena
    if "-" in token:
        parts = [p for p in token.split("-") if p]
        return len(parts) >= 2 and all(fold(p) in FIRST_NAMES_FOLDED for p in parts)
    return False


def is_known_surname(token: str) -> bool:
    f = fold(token)
    if f in SURNAMES_FOLDED:
        return True
    if "-" in token:
        return any(fold(p) in SURNAMES_FOLDED for p in token.split("-"))
    return False


def is_stopword(token: str) -> bool:
    return fold(token.rstrip(".")) in STOPWORDS_FOLDED


def is_role_word(token: str) -> bool:
    return fold(token) in ROLE_WORDS_FOLDED
