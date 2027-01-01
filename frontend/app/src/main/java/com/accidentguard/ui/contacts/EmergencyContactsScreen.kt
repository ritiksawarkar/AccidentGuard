package com.accidentguard.ui.contacts

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavController
import com.accidentguard.data.model.EmergencyContact
import com.accidentguard.ui.components.*
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.*
import com.accidentguard.viewmodel.ContactViewModel

@Composable
fun EmergencyContactsScreen(
    navController: NavController,
    viewModel: ContactViewModel,
    startInHistory: Boolean = false
) {
    val colors = LocalUserColors.current
    val state by viewModel.uiState.collectAsState()
    val context = LocalContext.current

    var historyTab by rememberSaveable(startInHistory) { mutableStateOf(startInHistory) }
    var pairing by remember { mutableStateOf("") }
    var showAddDialog by remember { mutableStateOf(false) }
    var newName by remember { mutableStateOf("") }
    var newPhone by remember { mutableStateOf("") }
    var newRel by remember { mutableStateOf("Family") }
    var newIsPrimary by remember { mutableStateOf(false) }
    var addValidationError by remember { mutableStateOf<String?>(null) }

    var showEditDialog by remember { mutableStateOf(false) }
    var editContact by remember { mutableStateOf<EmergencyContact?>(null) }
    var editName by remember { mutableStateOf("") }
    var editPhone by remember { mutableStateOf("") }
    var editRel by remember { mutableStateOf("") }
    var editIsPrimary by remember { mutableStateOf(false) }
    var editValidationError by remember { mutableStateOf<String?>(null) }

    var contactToDelete by remember { mutableStateOf<EmergencyContact?>(null) }

    val palette = historyColors()
    val history: CallHistoryViewModel = androidx.lifecycle.viewmodel.compose.viewModel()
    val historyScroll = rememberLazyListState()
    val contactsScroll = rememberLazyListState()
    var search by rememberSaveable { mutableStateOf("") }
    val term = search.trim()
    val contacts = remember(state.contacts, term) {
        val digits = term.filter(Char::isDigit)
        state.contacts.filter {
            it.name.contains(term, true) || it.phoneNumber.contains(term) ||
                (digits.isNotEmpty() && it.phoneNumber.filter(Char::isDigit).contains(digits)) ||
                it.relationshipType.contains(term, true) || it.status.contains(term, true)
        }.sortedByDescending { it.isPrimary }
    }
    val invitations = state.incoming.filter { it.inviter.orEmpty().contains(term, true) || it.status.contains(term, true) }

    val snackbarHostState = remember { SnackbarHostState() }
    LaunchedEffect(state.errorMessage) {
        state.errorMessage?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.clearMessages()
        }
    }
    LaunchedEffect(state.successMessage) {
        state.successMessage?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.clearMessages()
        }
    }

    fun isValidPhone(phone: String): Boolean {
        val digits = phone.filter { it.isDigit() }
        return digits.length in 7..15
    }

    fun edit(contact: EmergencyContact) {
        editContact = contact
        editName = contact.name
        editPhone = contact.phoneNumber
        editRel = contact.relationshipType
        editIsPrimary = contact.isPrimary
        editValidationError = null
        pairing = ""
        showEditDialog = true
    }

    val entry = remember { navController.currentBackStackEntry }
    LaunchedEffect(entry, state.contacts) {
        val handle = entry?.savedStateHandle ?: return@LaunchedEffect
        val id = handle.get<Long>("manage_contact") ?: return@LaunchedEffect
        state.contacts.firstOrNull { it.id == id }?.let {
            handle.remove<Long>("manage_contact")
            edit(it)
        }
    }
    LaunchedEffect(search) { if (search.isNotEmpty()) contactsScroll.scrollToItem(0) }

    Scaffold(
        topBar = {
            ContactsHeader(state.contacts.size, historyTab,
                back = {
                    if (!navController.popBackStack()) navController.navigate(Screen.Dashboard.route)
                },
                add = {
                    addValidationError = null
                    pairing = ""
                    showAddDialog = true
                },
                tab = { historyTab = it }
            )
        },
        bottomBar = { UserBottomNavigation(navController) },
        snackbarHost = { SnackbarHost(snackbarHostState) },
        containerColor = palette.background
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding)) {
            if (historyTab) {
                CallHistoryPanel(navController, history, historyScroll)
            } else {
                HistorySearchBar(search, "Search contacts", { search = it })
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    state = contactsScroll,
                    contentPadding = PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    item {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            TextButton(onClick = viewModel::generateCode, enabled = !state.isLoading,
                                modifier = Modifier.weight(1f)) { Text("Get pairing code", color = palette.purple) }
                            IconButton(onClick = viewModel::refreshAll, enabled = !state.isLoading) {
                                Icon(Icons.Rounded.Refresh, "Refresh contacts", tint = palette.purple)
                            }
                            IconButton(onClick = { navController.navigate(Screen.FamilyRescue.route) }) {
                                Icon(Icons.Rounded.LocalShipping, "Track family rescue", tint = palette.purple)
                            }
                        }
                    }
                    if (state.isLoading) item { LinearProgressIndicator(Modifier.fillMaxWidth(), color = palette.purple) }
                    if (invitations.isNotEmpty()) {
                        item {
                            Text(
                                text = "Invitations and consent (${invitations.size})",
                                color = colors.textPrimary,
                                fontSize = 15.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                        items(invitations, key = { "inv-${it.id}" }) { invitation ->
                            Card(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(18.dp),
                                colors = CardDefaults.cardColors(containerColor = colors.cardSurface),
                                border = BorderStroke(1.dp, UserElectricBlue.copy(alpha = 0.35f))
                            ) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(14.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            text = invitation.inviter ?: "Inviter name unavailable",
                                            color = colors.textPrimary,
                                            fontSize = 15.sp,
                                            fontWeight = FontWeight.Bold
                                        )
                                        Text(
                                            text = invitation.status,
                                            color = colors.textSecondary,
                                            fontSize = 12.sp
                                        )
                                    }
                                    if (invitation.status == "ACCEPTED") {
                                        TextButton(onClick = { viewModel.revoke(invitation.id) }) { Text("Withdraw consent") }
                                    } else Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Button(
                                            onClick = { viewModel.acceptInvitation(invitation.id) },
                                            colors = ButtonDefaults.buttonColors(containerColor = UserSafeGreen),
                                            shape = RoundedCornerShape(10.dp),
                                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                                        ) {
                                            Text("Accept", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                                        }
                                        OutlinedButton(
                                            onClick = { viewModel.rejectInvitation(invitation.id) },
                                            shape = RoundedCornerShape(10.dp),
                                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                                        ) {
                                            Text("Decline", color = UserDangerRed, fontSize = 12.sp)
                                        }
                                    }
                                }
                            }
                        }
                    }
                    if (!state.isLoading && contacts.isEmpty() && invitations.isEmpty()) {
                        item {
                            Text(if (term.isEmpty()) "No emergency contacts yet" else "No matching contacts",
                                modifier = Modifier.fillMaxWidth().padding(vertical = 20.dp),
                                color = palette.text, fontSize = 16.sp, textAlign = TextAlign.Center)
                        }
                    }
                    items(contacts, key = { it.id }) { contact ->
                        var menu by remember { mutableStateOf(false) }
                        Surface(shape = RoundedCornerShape(16.dp), color = palette.surface) {
                            Row(Modifier.fillMaxWidth().clickable { edit(contact) }.padding(12.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                ContactAvatar(contact.name)
                                Column(Modifier.weight(1f).padding(horizontal = 10.dp)) {
                                    Text(contact.name, color = palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                                    Text(contact.phoneNumber, color = palette.muted, fontSize = 13.sp)
                                    val paired = contact.status == "ACCEPTED" && contact.pairedAt != null
                                    val status = when {
                                        paired -> "Paired"
                                        contact.status == "PENDING" && contact.pairedAt != null -> "Pending consent"
                                        contact.status == "REJECTED" -> "Declined"
                                        else -> "Unpaired"
                                    }
                                    Text(listOfNotNull("Primary".takeIf { contact.isPrimary },
                                        contact.relationshipType, status).joinToString(" · "),
                                        color = if (paired) palette.success else palette.muted, fontSize = 12.sp)
                                }
                                if (isValidPhone(contact.phoneNumber)) PhoneButton("Dial ${contact.name}") {
                                    openDialer(context, contact.phoneNumber)
                                }
                                Box {
                                    IconButton(onClick = { menu = true }) {
                                        Icon(Icons.Rounded.MoreVert, "Manage ${contact.name}", tint = palette.muted)
                                    }
                                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                                        DropdownMenuItem(text = { Text("Edit or pair") }, onClick = { menu = false; edit(contact) })
                                        DropdownMenuItem(text = { Text("Remove") }, onClick = { menu = false; contactToDelete = contact })
                                    }
                                }
                            }
                        }
                    }
                    item {
                        Text("Only paired contacts who accept your invitation can receive emergency calls. To receive calls, share your code privately. The inviter enters it when adding or editing your number. Then accept their invitation.",
                            color = palette.muted, fontSize = 13.sp, lineHeight = 19.sp)
                    }
                }
            }
        }
    }

    state.code?.let { code ->
        AlertDialog(onDismissRequest = viewModel::hideCode,
            properties = androidx.compose.ui.window.DialogProperties(
                securePolicy = androidx.compose.ui.window.SecureFlagPolicy.SecureOn),
            title = { Text("Single-use pairing code") },
            text = { Text("$code\n\nValid for 10 minutes. Only share directly with the intended inviter.") },
            confirmButton = { TextButton(onClick = viewModel::hideCode) { Text("Hide") } })
    }

    // Add Dialog
    if (showAddDialog) {
        AlertDialog(
            onDismissRequest = { showAddDialog = false },
            containerColor = colors.cardSurface,
            title = { Text("Add Emergency Contact", color = colors.textPrimary, fontWeight = FontWeight.Bold) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(pairing, { pairing = it.take(16) },
                        label = { Text("Pairing code for invitations") }, singleLine = true)
                    OutlinedTextField(
                        value = newName,
                        onValueChange = { newName = it; addValidationError = null },
                        label = { Text("Full Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = newPhone,
                        onValueChange = { newPhone = it; addValidationError = null },
                        label = { Text("Phone with country code") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = newRel,
                        onValueChange = { newRel = it },
                        label = { Text("Relationship (Father, Spouse, Friend)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text("Primary Emergency Contact", color = colors.textPrimary, fontSize = 13.sp)
                        Switch(checked = newIsPrimary, onCheckedChange = { newIsPrimary = it })
                    }
                    addValidationError?.let {
                        Text(it, color = UserDangerRed, fontSize = 12.sp)
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        when {
                            newName.trim().length < 2 -> addValidationError = "Enter a valid contact name."
                            !isValidPhone(newPhone) -> addValidationError = "Enter a valid phone number (7–15 digits)."
                            else -> {
                                viewModel.addContact(newName.trim(), newPhone.trim(), newRel.trim().ifBlank { "Family" }, newIsPrimary, pairing)
                                showAddDialog = false
                                newName = ""
                                newPhone = ""
                                newRel = "Family"
                                newIsPrimary = false
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = UserElectricBlue)
                ) { Text("Add Contact", color = Color.White, fontWeight = FontWeight.Bold) }
            },
            dismissButton = {
                TextButton(onClick = { showAddDialog = false }) { Text("Cancel", color = colors.textSecondary) }
            }
        )
    }

    // Edit Dialog
    if (showEditDialog && editContact != null) {
        AlertDialog(
            onDismissRequest = { showEditDialog = false },
            containerColor = colors.cardSurface,
            title = { Text("Edit Contact", color = colors.textPrimary, fontWeight = FontWeight.Bold) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(pairing, { pairing = it.take(16) },
                        label = { Text("Pairing code for invitations") }, singleLine = true)
                    OutlinedTextField(
                        value = editName,
                        onValueChange = { editName = it; editValidationError = null },
                        label = { Text("Full Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = editPhone,
                        onValueChange = { editPhone = it; editValidationError = null },
                        label = { Text("Phone with country code") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = editRel,
                        onValueChange = { editRel = it },
                        label = { Text("Relationship") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text("Primary Emergency Contact", color = colors.textPrimary, fontSize = 13.sp)
                        Switch(checked = editIsPrimary, onCheckedChange = { editIsPrimary = it })
                    }
                    editValidationError?.let {
                        Text(it, color = UserDangerRed, fontSize = 12.sp)
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        when {
                            editName.trim().length < 2 -> editValidationError = "Enter a valid contact name."
                            !isValidPhone(editPhone) -> editValidationError = "Enter a valid phone number."
                            else -> {
                                viewModel.updateContact(
                                    editContact!!.id,
                                    editName.trim(),
                                    editPhone.trim(),
                                    editRel.trim().ifBlank { "Family" },
                                    editIsPrimary, pairing
                                )
                                showEditDialog = false
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = UserElectricBlue)
                ) { Text("Save", color = Color.White, fontWeight = FontWeight.Bold) }
            },
            dismissButton = {
                TextButton(onClick = { showEditDialog = false }) { Text("Cancel", color = colors.textSecondary) }
            }
        )
    }

    // Delete Confirmation Dialog
    contactToDelete?.let { contact ->
        AlertDialog(
            onDismissRequest = { contactToDelete = null },
            containerColor = colors.cardSurface,
            title = { Text("Remove Contact?", color = colors.textPrimary, fontWeight = FontWeight.Bold) },
            text = {
                Text(
                    text = "Remove ${contact.name} (${contact.phoneNumber}) from your emergency broadcast list?",
                    color = colors.textSecondary
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        viewModel.deleteContact(contact.id)
                        contactToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = UserDangerRed)
                ) { Text("Remove", color = Color.White, fontWeight = FontWeight.Bold) }
            },
            dismissButton = {
                TextButton(onClick = { contactToDelete = null }) {
                    Text("Cancel", color = colors.textSecondary)
                }
            }
        )
    }
}
