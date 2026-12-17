import asyncio
from datetime import datetime, timedelta
import os
import sqlite3
import discord
from discord import app_commands
from discord.ext import commands

# --- CONFIGURATION ---
GUILD_ID = 1339595718092132352
INFRACTION_CHANNEL_ID = 1478108165139595398
LOGS_CHANNEL_ID = 1537956394320535572  # Dedicated bot logs channel
ANON_INFRACTION_LOGS_CHANNEL_ID = 1353809515249668137  # Anonymous infractions logs channel
TICKET_CATEGORY_ID = 1538254116709605516
INFRACTION_IMAGE_URL = (
    "https://media.discordapp.net/attachments/1548471191742713897/1570921830364217384/IMG_3511.jpg?ex=6b016c36&is=6b001ab6&hm=bfa6eabe130185957755ba98c3125e2fb4441ba15246c50d4ba78cdedc8767d1&format=webp"
)

# Exempt Role ID for Cooldown, Raid Alert, and Infraction Limit bypass
EXEMPT_ROLE_ID = 1341536545299103825
# Role to ping if a potential raid is detected
RAID_ALERT_ROLE_ID = 1341536131342270556

# Allowed Staff Role IDs for general commands
ALLOWED_ROLE_IDS = [
    1341536545299103825,
    1341537056274251877,
    1341537320213418005,
    1341536131342270556,
    1341553030281039963,
    1341554101397487687,
    1529834208405753997,
]

# Exclusive Role IDs allowed to use the /say command
SAY_COMMAND_ROLE_IDS = [
    1341536131342270556,
    1341537320213418005,
    1341537056274251877,
    1341536545299103825,
]

# Tracking dictionaries: {user_id: [datetime1, datetime2, ...]}
dm_tracking = {}
infraction_tracking = {}

# Initialize bot intents
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)


# --- DATABASE SETUP ---
def init_db():
  conn = sqlite3.connect("infractions.db")
  cursor = conn.cursor()
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS infractions (
            case_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            user_name TEXT,
            staff_id INTEGER,
            staff_name TEXT,
            punishment TEXT,
            reason TEXT,
            notes TEXT,
            timestamp TEXT,
            status TEXT
        )
    """)
  conn.commit()
  conn.close()


init_db()


# Check if user has one of the allowed staff roles
def has_staff_role():
  async def predicate(interaction: discord.Interaction):
    if not interaction.guild:
      return False
    if interaction.user.guild_permissions.administrator:
      return True
    return any(role.id in ALLOWED_ROLE_IDS for role in interaction.user.roles)

  return app_commands.check(predicate)


# Check if user has one of the specific roles for /say
def has_say_role():
  async def predicate(interaction: discord.Interaction):
    if not interaction.guild:
      return False
    if interaction.user.guild_permissions.administrator:
      return True
    return any(role.id in SAY_COMMAND_ROLE_IDS for role in interaction.user.roles)

  return app_commands.check(predicate)


@bot.event
async def on_ready():
  try:
    if GUILD_ID:
      guild = discord.Object(id=GUILD_ID)
      bot.tree.copy_global_to(guild=guild)
      bot.tree.clear_commands(guild=None)
      await bot.tree.sync(guild=None)
      synced = await bot.tree.sync(guild=guild)
      print(
          f"Synced {len(synced)} command(s) instantly to guild. Logged in as"
          f" {bot.user}"
      )
    else:
      synced = await bot.tree.sync()
      print(
          f"Synced {len(synced)} global command(s). Logged in as {bot.user}"
      )
  except Exception as e:
    print(e)


# Helper function to send command logs
async def send_command_log(
    interaction: discord.Interaction,
    title: str,
    details: dict,
    extra_content: str = None,
):
  channel = bot.get_channel(LOGS_CHANNEL_ID)
  if not channel:
    return

  embed = discord.Embed(
      title=f"📋 Command Log: /{title}",
      color=discord.Color.from_rgb(0, 0, 0),
      timestamp=datetime.utcnow(),
  )
  embed.add_field(
      name="Staff Member",
      value=f"{interaction.user.mention}\n(`{interaction.user.id}`)",
      inline=True,
  )
  embed.add_field(
      name="Channel",
      value=f"{interaction.channel.mention} (`{interaction.channel.id}`)",
      inline=True,
  )

  for key, value in details.items():
    embed.add_field(name=key, value=str(value), inline=False)

  embed.set_footer(
      text=f"Executed by {interaction.user.name}",
      icon_url=interaction.user.display_avatar.url,
  )

  await channel.send(content=extra_content, embed=embed)


# Shared helper for issuing standard and anonymous infractions
async def issue_infraction_record(
    interaction: discord.Interaction,
    user: discord.Member,
    reason: str,
    punishment: str,
    notes: str = "None",
    anonymous: bool = False,
):
  user_id = interaction.user.id
  now = datetime.utcnow()

  is_exempt = interaction.user.guild_permissions.administrator or any(
      role.id == EXEMPT_ROLE_ID for role in interaction.user.roles
  )

  if not is_exempt:
    if user_id not in infraction_tracking:
      infraction_tracking[user_id] = []

    two_hours_ago = now - timedelta(hours=2)
    infraction_tracking[user_id] = [
        t for t in infraction_tracking[user_id] if t > two_hours_ago
    ]

    one_hour_ago = now - timedelta(hours=1)
    recent_infractions_1hr = [
        t for t in infraction_tracking[user_id] if t > one_hour_ago
    ]

    if len(recent_infractions_1hr) >= 5:
      await interaction.response.send_message(
          "⚠️ You have issued more than 5 infractions in the past hour. You are"
          " on a **2-hour cooldown** from issuing further infractions.",
          ephemeral=True,
      )
      return

  await interaction.response.defer(ephemeral=True)

  if not is_exempt:
    infraction_tracking[user_id].append(now)

  timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S UTC")
  stored_staff_name = "Anonymous" if anonymous else str(interaction.user)

  conn = sqlite3.connect("infractions.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT INTO infractions (user_id, user_name, staff_id, staff_name, punishment, reason, notes, timestamp, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,
      (
          user.id,
          str(user),
          interaction.user.id,
          stored_staff_name,
          punishment,
          reason,
          notes,
          timestamp_str,
          "Active",
      ),
  )
  conn.commit()
  case_id = cursor.lastrowid
  conn.close()

  embed = discord.Embed(
      title="San Diego Staff Punishment",
      color=discord.Color.from_rgb(0, 0, 0),
  )
  embed.add_field(
      name="User:",
      value=f"{user.mention}\n(`{user.id}`)",
      inline=True,
  )
  if anonymous:
    embed.add_field(
        name="Staff Member:",
        value="Anonymous",
        inline=True,
    )
    footer_text = f"Issued by Anonymous | Case number: {case_id}"
    footer_icon = bot.user.display_avatar.url if bot.user else None
  else:
    embed.add_field(
        name="Staff Member:",
        value=f"{interaction.user.mention}\n(`{interaction.user.id}`)",
        inline=True,
    )
    footer_text = f"Issued by {interaction.user.name} | Case number: {case_id}"
    footer_icon = interaction.user.display_avatar.url

  embed.add_field(name="Punishment:", value=punishment, inline=False)
  embed.add_field(name="Reason:", value=reason, inline=False)
  embed.add_field(name="Date:", value=timestamp_str, inline=True)
  embed.add_field(name="Notes:", value=notes, inline=False)
  embed.set_image(url=INFRACTION_IMAGE_URL)
  embed.set_footer(text=footer_text, icon_url=footer_icon)

  channel = bot.get_channel(INFRACTION_CHANNEL_ID)
  if channel:
    await channel.send(content=f"{user.mention}", embed=embed)

  try:
    await user.send(
        content="You have received an infraction in **San Diego Streets**:",
        embed=embed,
    )
  except discord.Forbidden:
    pass

  command_label = "anon_infraction" if anonymous else "infraction"
  await interaction.followup.send(
      f"{'Anonymous infraction' if anonymous else 'Infraction'} successfully"
      f" issued! Case number: **{case_id}**",
      ephemeral=True,
  )

  if anonymous:
    anon_log_channel = bot.get_channel(ANON_INFRACTION_LOGS_CHANNEL_ID)
    if anon_log_channel:
      anon_log_embed = discord.Embed(
          title=f"🕵️ Anonymous Infraction Log | Case #{case_id}",
          color=discord.Color.from_rgb(0, 0, 0),
          timestamp=datetime.utcnow(),
      )
      anon_log_embed.add_field(
          name="Issued By (Staff):",
          value=f"{interaction.user.mention}\n(`{interaction.user.id}`)",
          inline=True,
      )
      anon_log_embed.add_field(
          name="Target User:",
          value=f"{user.mention}\n(`{user.id}`)",
          inline=True,
      )
      anon_log_embed.add_field(name="Punishment:", value=punishment, inline=False)
      anon_log_embed.add_field(name="Reason:", value=reason, inline=False)
      anon_log_embed.add_field(name="Notes:", value=notes, inline=False)
      anon_log_embed.set_footer(
          text=f"Case #{case_id} | {timestamp_str}",
          icon_url=interaction.user.display_avatar.url,
      )
      await anon_log_channel.send(embed=anon_log_embed)

  await send_command_log(
      interaction,
      command_label,
      {
          "Case ID": case_id,
          "Anonymous": "Yes" if anonymous else "No",
          "Target User": f"{user.mention} (`{user.id}`)",
          "Punishment": punishment,
          "Reason": reason,
          "Notes": notes,
      },
  )


# --- 1. /dm command ---
@bot.tree.command(
    name="dm", description="Send a direct message to any user via the bot."
)
@app_commands.describe(
    user="The user you want to DM", message="The message to send"
)
@has_staff_role()
async def dm(
    interaction: discord.Interaction, user: discord.Member, message: str
):
  user_id = interaction.user.id
  now = datetime.utcnow()

  is_exempt = interaction.user.guild_permissions.administrator or any(
      role.id == EXEMPT_ROLE_ID for role in interaction.user.roles
  )

  if not is_exempt:
    if user_id in dm_tracking and dm_tracking[user_id]:
      last_used = dm_tracking[user_id][-1]
      time_diff = now - last_used
      if time_diff < timedelta(minutes=5):
        remaining_seconds = int(
            (timedelta(minutes=5) - time_diff).total_seconds()
        )
        mins, secs = divmod(remaining_seconds, 60)
        await interaction.response.send_message(
            f"You are on cooldown for `/dm`. Please wait `{mins}m {secs}s`"
            " before sending another DM.",
            ephemeral=True,
        )
        return

  try:
    await user.send(message)
    await interaction.response.send_message(
        f"Successfully sent a DM to {user.mention}.", ephemeral=True
    )
  except discord.Forbidden:
    await interaction.response.send_message(
        f"Could not send a DM to {user.mention}. Their DMs might be closed.",
        ephemeral=True,
    )
    return

  extra_content = None
  log_details = {
      "Target User": f"{user.mention} (`{user.id}`)",
      "Message Content": message,
  }

  if not is_exempt:
    if user_id not in dm_tracking:
      dm_tracking[user_id] = []

    two_hours_ago = now - timedelta(hours=2)
    dm_tracking[user_id] = [
        t for t in dm_tracking[user_id] if t > two_hours_ago
    ]
    dm_tracking[user_id].append(now)

    log_details["DMs in Last 2 Hours"] = len(dm_tracking[user_id])

    if len(dm_tracking[user_id]) >= 6:
      extra_content = (
          f"⚠️ <@&{RAID_ALERT_ROLE_ID}> **Potential Raid Alert:**"
          f" {interaction.user.mention} has sent"
          f" `{len(dm_tracking[user_id])}` DMs within the last 2 hours!"
      )
  else:
    log_details["DMs in Last 2 Hours"] = "Exempt (Staff/Admin)"

  await send_command_log(
      interaction, "dm", log_details, extra_content=extra_content
  )


# --- 2. /say command ---
@bot.tree.command(
    name="say", description="Make the bot say a message in this channel."
)
@app_commands.describe(message="The message you want the bot to say")
@has_say_role()
async def say(interaction: discord.Interaction, message: str):
  await interaction.response.defer(ephemeral=True)
  await interaction.channel.send(message)
  await interaction.followup.send("Message sent!", ephemeral=True)

  await send_command_log(interaction, "say", {"Broadcast Message": message})


# --- 3. /infraction issue command ---
@bot.tree.command(
    name="infraction", description="Issue an infraction to a user."
)
@app_commands.describe(
    user="The user receiving the infraction",
    reason="The reason for the infraction",
    punishment="The punishment given (e.g. Strike, Warning, Ban)",
    notes="Additional notes (leave blank for None)",
)
@has_staff_role()
async def infraction_issue(
    interaction: discord.Interaction,
    user: discord.Member,
    reason: str,
    punishment: str,
    notes: str = "None",
):
  await issue_infraction_record(
      interaction=interaction,
      user=user,
      reason=reason,
      punishment=punishment,
      notes=notes,
      anonymous=False,
  )


# --- 4. /anon_infraction issue command ---
@bot.tree.command(
    name="anon_infraction",
    description="Issue an anonymous infraction to a user.",
)
@app_commands.describe(
    user="The user receiving the infraction",
    reason="The reason for the infraction",
    punishment="The punishment given (e.g. Strike, Warning, Ban)",
    notes="Additional notes (leave blank for None)",
)
@has_staff_role()
async def anon_infraction_issue(
    interaction: discord.Interaction,
    user: discord.Member,
    reason: str,
    punishment: str,
    notes: str = "None",
):
  await issue_infraction_record(
      interaction=interaction,
      user=user,
      reason=reason,
      punishment=punishment,
      notes=notes,
      anonymous=True,
  )


# --- 5. /revoke infraction command ---
@bot.tree.command(
    name="revoke", description="Revoke an infraction using its Case ID."
)
@app_commands.describe(infraction_id="The Case ID of the infraction to revoke")
@has_staff_role()
async def infraction_revoke(
    interaction: discord.Interaction, infraction_id: int
):
  conn = sqlite3.connect("infractions.db")
  cursor = conn.cursor()
  cursor.execute(
      "SELECT status, user_id FROM infractions WHERE case_id = ?",
      (infraction_id,),
  )
  row = cursor.fetchone()

  if not row:
    conn.close()
    await interaction.response.send_message(
        f"No infraction found with Case ID **{infraction_id}**.", ephemeral=True
    )
    return

  if row[0] == "Revoked":
    conn.close()
    await interaction.response.send_message(
        f"Infraction Case ID **{infraction_id}** is already revoked.",
        ephemeral=True,
    )
    return

  cursor.execute(
      "UPDATE infractions SET status = 'Revoked' WHERE case_id = ?",
      (infraction_id,),
  )
  conn.commit()
  conn.close()

  await interaction.response.send_message(
      f"Successfully revoked infraction Case ID **{infraction_id}**.",
      ephemeral=True,
  )

  await send_command_log(
      interaction, "revoke", {"Revoked Case ID": infraction_id}
  )


# --- 6. /user_infractions command ---
@bot.tree.command(
    name="user_infractions",
    description="View infraction history for a specific user.",
)
@app_commands.describe(user="The user whose infractions you want to view")
@has_staff_role()
async def user_infractions(
    interaction: discord.Interaction, user: discord.Member
):
  conn = sqlite3.connect("infractions.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT case_id, punishment, reason, timestamp, status, staff_name 
        FROM infractions WHERE user_id = ?
    """,
      (user.id,),
  )
  rows = cursor.fetchall()
  conn.close()

  embed = discord.Embed(
      title=f"Infraction History for {user.name}",
      color=discord.Color.blue(),
      timestamp=datetime.utcnow(),
  )

  if not rows:
    embed.description = (
        "This user has no infractions recorded in the database."
    )
  else:
    for row in rows:
      case_id, punishment, reason, timestamp, status, staff_name = row
      value_text = (
          f"**Punishment:** {punishment}\n**Reason:** {reason}\n**Date:**"
          f" {timestamp}\n**Status:** {status}\n**Staff:** {staff_name}"
      )
      embed.add_field(name=f"Case #{case_id}", value=value_text, inline=False)

  await interaction.response.send_message(embed=embed, ephemeral=True)

  await send_command_log(
      interaction,
      "user_infractions",
      {"Queried User": f"{user.mention} (`{user.id}`)"},
  )


# --- 7. Auto-Message on Ticket Category Channel Creation/Update ---
processed_ticket_channels = set()


async def send_ticket_message_if_eligible(channel):
  if isinstance(channel, discord.TextChannel):
    if channel.category and channel.category.id == TICKET_CATEGORY_ID:
      if channel.id in processed_ticket_channels:
        return

      processed_ticket_channels.add(channel.id)

      # Wait 2 seconds to let the ticket bot finish setup and permissions
      await asyncio.sleep(2)

      support_message = (
          "Explain the issue briefly, our support team will get to you soon.\n"
          "-# *San Diego, handling support tickets 24/7* "
          "https://discord.com/channels/1339595718092132352/1478031839435161800/1538267116229238935"
      )
      try:
        await channel.send(support_message)
      except discord.Forbidden:
        print(
            f"Failed to send ticket greeting in {channel.name}: Missing"
            " permissions."
        )
      except Exception as e:
        print(f"Error sending ticket greeting: {e}")


@bot.event
async def on_guild_channel_create(channel: discord.abc.GuildChannel):
  await send_ticket_message_if_eligible(channel)


@bot.event
async def on_guild_channel_update(
    before: discord.abc.GuildChannel, after: discord.abc.GuildChannel
):
  await send_ticket_message_if_eligible(after)


# Error handler for role checks
@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
):
  if isinstance(error, app_commands.errors.CheckFailure):
    if not interaction.response.is_done():
      await interaction.response.send_message(
          "You do not have the required staff roles to use this command.",
          ephemeral=True,
      )
  else:
    print(error)


# --- RUN BOT LOCALLY ---
if __name__ == "__main__":
  bot.run(
      "MTUzNzgyMTg0NTQzMDk5NzA0Mw.GlJjXN.fCTUdVHyykz0j-Bj1B4nS-e0_vwNEBou6I2kHc"
  )